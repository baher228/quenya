const {
  CfnParameter, CfnOutput, Duration, RemovalPolicy,
  aws_ec2: ec2, aws_ecs: ecs, aws_ecr: ecr, aws_logs: logs,
  aws_elasticloadbalancingv2: elb, aws_certificatemanager: acm,
  aws_secretsmanager: sm, aws_scheduler: scheduler, aws_scheduler_targets: targets,
  aws_cloudwatch: cw, aws_cloudwatch_actions: actions, aws_sns: sns,
  aws_sns_subscriptions: subscriptions, aws_sqs: sqs, aws_events: events,
  aws_events_targets: eventTargets,
} = require('aws-cdk-lib');

module.exports = function runtime(stack, { vpc, db, storage, email, production }) {
  const context = key => stack.node.tryGetContext(key);
  const phase = context('phase') || 'data';
  if (!['data', 'prepare', 'api', 'live'].includes(phase)) throw Error('Invalid phase');
  const live = phase === 'live';
  if (live && (!production || context('writers') !== 'vps-drained')) {
    throw Error('Live requires production and confirmed VPS drain');
  }
  const repo = new ecr.Repository(stack, 'Releases', {
    imageScanOnPush: true, imageTagMutability: ecr.TagMutability.IMMUTABLE,
    removalPolicy: RemovalPolicy.RETAIN,
  });
  new CfnOutput(stack, 'Repository', { value: repo.repositoryUri });
  if (phase === 'data') return;

  const parameter = (id, allowedPattern) =>
    new CfnParameter(stack, id, { type: 'String', allowedPattern }).valueAsString;
  const digest = parameter('ImageDigest', 'sha256:[0-9a-f]{64}');
  const secret = sm.Secret.fromSecretCompleteArn(stack, 'Settings',
    parameter('SettingsArn', 'arn:aws:secretsmanager:eu-west-2:[0-9]{12}:secret:.+'));
  const cluster = new ecs.Cluster(stack, 'Cluster', { vpc });
  const topic = new sns.Topic(stack, 'Operations');
  topic.addSubscription(new subscriptions.EmailSubscription(email.valueAsString));
  const min = Duration.minutes;
  function alarm(id, metric, threshold, low = false, periods = 1) {
    const a = new cw.Alarm(stack, id, {
      metric, threshold, evaluationPeriods: periods,
      comparisonOperator: low ? cw.ComparisonOperator.LESS_THAN_THRESHOLD :
        cw.ComparisonOperator.GREATER_THAN_THRESHOLD,
      treatMissingData: low ? cw.TreatMissingData.BREACHING : cw.TreatMissingData.NOT_BREACHING,
    });
    a.addAlarmAction(new actions.SnsAction(topic));
  }
  alarm('StorageLow', db.metricFreeStorageSpace({ period: min(5) }), 25 * 1024 ** 3, true);
  alarm('DatabaseBusy', db.metricCPUUtilization({ period: min(5) }), 80, false, 3);

  const network = { assignPublicIp: true, vpcSubnets: { subnetType: ec2.SubnetType.PUBLIC } };
  function group(name) {
    const sg = new ec2.SecurityGroup(stack, name, { vpc });
    db.connections.allowDefaultPortFrom(sg);
    return sg;
  }
  const apiSG = group('ApiNetwork');
  const jobsSG = group('JobsNetwork');
  const logGroup = new logs.LogGroup(stack, 'RuntimeLogs', {
    retention: logs.RetentionDays.ONE_MONTH, removalPolicy: RemovalPolicy.RETAIN,
  });
  function task(name, role, cpu = 1024, memoryLimitMiB = 4096) {
    const def = new ecs.FargateTaskDefinition(stack, name + 'Task', { cpu, memoryLimitMiB });
    const container = def.addContainer('Quenya', {
      image: ecs.ContainerImage.fromRegistry(repo.repositoryUri + '@' + digest),
      command: ['python', '-m', 'app.aws_runtime', role],
      stopTimeout: Duration.seconds(120),
      environment: {
        QUENYA_RELEASE: digest, QUENYA_JOB_RUNNER: 'worker', QUENYA_AUTO_MIGRATE: '0',
        QUENYA_OPEN_SIGNUP: '0', QUENYA_DB_POOL_MAX: role === 'api' ? '8' : '3',
        QUENYA_S3_BUCKET: storage.bucketName, RDS_HOST: db.dbInstanceEndpointAddress,
        RDS_DATABASE: production ? 'quenya_live' : 'quenya_rehearsal',
      },
      secrets: { QUENYA_SETTINGS: ecs.Secret.fromSecretsManager(secret) },
      logging: ecs.LogDrivers.awsLogs({ logGroup, streamPrefix: name }),
    });
    repo.grantPull(def.obtainExecutionRole());
    if (role === 'api') container.addPortMappings({ containerPort: 8000 });
    if (role === 'upload_deletions') {
      storage.grantDelete(def.taskRole, 'uploads/*');
    } else if (role !== 'migrate') {
      storage.grantReadWrite(def.taskRole, 'display/*');
      if (role === 'api') storage.grantReadWrite(def.taskRole, 'uploads/*');
      if (role === 'retention') storage.grantDelete(def.taskRole, 'uploads/*');
    }
    return def;
  }
  const migration = task('Migration', 'migrate', 512, 1024);
  new CfnOutput(stack, 'MigrationArn', { value: migration.taskDefinitionArn });
  new CfnOutput(stack, 'ClusterName', { value: cluster.clusterName });
  new CfnOutput(stack, 'JobsGroup', { value: jobsSG.securityGroupId });
  new CfnOutput(stack, 'TaskSubnets', { value: vpc.publicSubnets.map(s => s.subnetId).join(',') });
  if (phase === 'prepare') return;

  const lb = new elb.ApplicationLoadBalancer(stack, 'Origin', {
    vpc, internetFacing: true, idleTimeout: Duration.seconds(180),
    dropInvalidHeaderFields: true,
  });
  const cert = acm.Certificate.fromCertificateArn(stack, 'Tls',
    parameter('CertificateArn', 'arn:aws:acm:eu-west-2:[0-9]{12}:certificate/.+'));
  const listener = lb.addListener('Https', {
    port: 443, certificates: [cert], sslPolicy: elb.SslPolicy.RECOMMENDED_TLS,
  });
  function service(name, role, sg, desiredCount) {
    const svc = new ecs.FargateService(stack, name, {
      ...network, cluster, taskDefinition: task(name, role), securityGroups: [sg],
      desiredCount, circuitBreaker: { rollback: true }, minHealthyPercent: 100,
      healthCheckGracePeriod: role === 'api' ? min(4) : undefined,
    });
    alarm(name + 'Memory', svc.metricMemoryUtilization({ period: min(1) }), 75, false, 5);
    return svc;
  }
  const api = service('Api', 'api', apiSG, production ? 2 : 1);
  const tg = listener.addTargets('Backend', {
    port: 8000, protocol: elb.ApplicationProtocol.HTTP, targets: [api],
    healthCheck: { path: '/api/ready', healthyThresholdCount: 2, interval: Duration.seconds(30) },
    deregistrationDelay: Duration.seconds(120),
  });
  if (production) api.autoScaleTaskCount({ minCapacity: 2, maxCapacity: 6 })
    .scaleOnCpuUtilization('Cpu', { targetUtilizationPercent: 60, scaleInCooldown: min(5) });
  alarm('NoReadyTasks', tg.metrics.healthyHostCount({ period: min(1) }), 1, true, 2);
  const sum = { period: min(1), statistic: 'Sum' };
  alarm('Errors', new cw.MathExpression({
    expression: 'IF(total>0,100*(errors+gateway)/total,0)', period: min(1),
    usingMetrics: {
      errors: lb.metrics.httpCodeTarget(elb.HttpCodeTarget.TARGET_5XX_COUNT, sum),
      gateway: lb.metrics.httpCodeElb(elb.HttpCodeElb.ELB_5XX_COUNT, sum),
      total: lb.metrics.requestCount(sum),
    },
  }), 1, false, 5);
  new CfnOutput(stack, 'LoadBalancer', { value: lb.loadBalancerDnsName });

  service('Worker', 'worker', jobsSG, live ? 1 : 0);
  if (live) {
    const age = new logs.MetricFilter(stack, 'QueueDelay', {
      logGroup, metricNamespace: 'Quenya/' + stack.stackName, metricName: 'QueueAgeSeconds',
      filterPattern: logs.FilterPattern.exists('$.queue_age'), metricValue: '$.queue_age',
    });
    alarm('QueueBacklog', age.metric({ statistic: 'Maximum', period: min(1) }), 5, false, 2);
    alarm('WorkerSilent', age.metric({ statistic: 'SampleCount', period: min(1) }), 1, true, 3);
  }
  const dlq = new sqs.Queue(stack, 'ScheduleFailures', { enforceSSL: true });
  alarm('MissedDispatch', dlq.metricApproximateNumberOfMessagesVisible(sum), 0);
  new events.Rule(stack, 'TaskFailures', {
    eventPattern: {
      source: ['aws.ecs'], detailType: ['ECS Task State Change'],
      detail: { clusterArn: [cluster.clusterArn], lastStatus: ['STOPPED'],
        containers: { exitCode: [{ numeric: ['>', 0] }] } },
    },
    targets: [new eventTargets.SnsTopic(topic, {
      message: events.RuleTargetInput.fromText('Quenya ECS task exited unsuccessfully. Check ECS events.'),
    })],
  });
  for (const [name, hours, cron] of [
    ['lv', 2], ['vinted', 3], ['retail', 24, 'cron(0 4 * * ? *)'],
    [context('retention') === 'confirmed' ? 'retention' : 'upload_deletions', 24, 'cron(30 5 * * ? *)'],
  ]) {
    const enabled = live;
    const cleanup = name === 'retention' || name === 'upload_deletions';
    const def = cleanup ? task(name, name, 256, 512) : task(name, name, 2048);
    new scheduler.Schedule(stack, name + 'Schedule', {
      enabled,
      schedule: cron ? scheduler.ScheduleExpression.expression(cron) :
        scheduler.ScheduleExpression.rate(Duration.hours(hours)),
      timeWindow: name === 'retail' ? scheduler.TimeWindow.off() :
        scheduler.TimeWindow.flexible(min(cleanup ? 15 : 10)),
      target: new targets.EcsRunFargateTask(cluster, {
        ...network, securityGroups: [jobsSG], taskDefinition: def,
        deadLetterQueue: dlq, retryAttempts: 1, maxEventAge: min(10),
      }),
    });
    const success = new logs.MetricFilter(stack, name + 'Success', {
      logGroup, metricNamespace: 'Quenya/' + stack.stackName, metricName: name,
      filterPattern: logs.FilterPattern.literal('"QUENYA_COMPLETE_' + name + '"'),
      metricValue: '1',
    });
    if (enabled) alarm(name + 'Stale', success.metric({ statistic: 'Sum', period: Duration.hours(1) }),
      1, true, hours + 2);
  }
};
