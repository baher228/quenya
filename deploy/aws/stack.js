const cdk = require('aws-cdk-lib');
const { aws_ec2: ec2, aws_rds: rds, aws_s3: s3, aws_budgets: budgets } = cdk;

function staging(app) {
  const stage = app.node.tryGetContext('stage') || 'rehearsal';
  if (!['rehearsal', 'production'].includes(stage)) throw Error('Invalid stage');
  const production = stage === 'production';
  const stack = new cdk.Stack(app, production ? 'QuenyaProduction' : 'QuenyaRehearsal', {
    env: { region: 'eu-west-2' },
    terminationProtection: true,
  });
  const email = new cdk.CfnParameter(stack, 'BudgetEmail', { type: 'String' });
  new budgets.CfnBudget(stack, 'GrossAccountSpend', {
    budget: {
      budgetType: 'COST', timeUnit: 'MONTHLY',
      budgetLimit: { amount: 600, unit: 'USD' },
      costTypes: { includeCredit: false, includeRefund: false },
    },
    notificationsWithSubscribers: [400, 500, 600, 600].map((threshold, i) => ({
      notification: {
        notificationType: i === 3 ? 'FORECASTED' : 'ACTUAL',
        comparisonOperator: 'GREATER_THAN', thresholdType: 'ABSOLUTE_VALUE', threshold,
      },
      subscribers: [{ subscriptionType: 'EMAIL', address: email.valueAsString }],
    })),
  });
  const vpc = new ec2.Vpc(stack, 'Network', {
    maxAzs: 2, natGateways: 0,
    subnetConfiguration: [
      { name: 'Compute', subnetType: ec2.SubnetType.PUBLIC },
      { name: 'Database', subnetType: ec2.SubnetType.PRIVATE_ISOLATED },
    ],
  });
  vpc.addGatewayEndpoint('Storage', { service: ec2.GatewayVpcEndpointAwsService.S3 });
  const storage = new s3.Bucket(stack, 'PrivateMedia', {
    blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
    encryption: s3.BucketEncryption.S3_MANAGED, enforceSSL: true,
    removalPolicy: cdk.RemovalPolicy.RETAIN,
  });

  const version = app.node.tryGetContext('postgres') || '17.11';
  if (!['15', '16', '17', '17.11'].includes(version)) throw Error('Review source version before deployment');
  const major = version.split('.')[0];
  const db = new rds.DatabaseInstance(stack, 'Postgres', {
    vpc, vpcSubnets: { subnetType: ec2.SubnetType.PRIVATE_ISOLATED },
    engine: rds.DatabaseInstanceEngine.postgres({
      version: rds.PostgresEngineVersion.of(version, major),
    }),
    instanceType: new ec2.InstanceType('t4g.large'),
    databaseName: production ? 'quenya_live' : 'quenya_rehearsal',
    credentials: rds.Credentials.fromGeneratedSecret('rehearsal_admin'),
    multiAz: true, publiclyAccessible: false, storageEncrypted: true,
    storageType: rds.StorageType.GP3, allocatedStorage: 100,
    backupRetention: cdk.Duration.days(14), deletionProtection: true,
    removalPolicy: cdk.RemovalPolicy.SNAPSHOT, allowMajorVersionUpgrade: false,
  });
  // Temporary SSM port forwarder. No SSH keys, inbound rules or database credentials.
  if (app.node.tryGetContext('tunnel') === 'yes') {
    const tunnel = new ec2.BastionHostLinux(stack, 'Tunnel', {
      vpc, subnetSelection: { subnetType: ec2.SubnetType.PUBLIC },
      instanceType: new ec2.InstanceType('t3.micro'),
      machineImage: ec2.MachineImage.latestAmazonLinux2023({ cachedInContext: false }),
      requireImdsv2: !production,
    });
    if (production) {
      const template = new ec2.CfnLaunchTemplate(stack, 'AdminTunnelTemplate', {
        launchTemplateData: { metadataOptions: { httpTokens: 'required' } },
      });
      tunnel.instance.instance.launchTemplate = {
        launchTemplateId: template.ref, version: template.attrLatestVersionNumber,
      };
    }
    db.connections.allowDefaultPortFrom(tunnel);
    new cdk.CfnOutput(stack, 'TunnelId', { value: tunnel.instanceId });
  }
  new cdk.CfnOutput(stack, 'Endpoint', { value: db.dbInstanceEndpointAddress });
  new cdk.CfnOutput(stack, 'AdminSecretArn', { value: db.secret.secretArn });
  new cdk.CfnOutput(stack, 'MediaBucket', { value: storage.bucketName });
  require('./runtime')(stack, { vpc, db, storage, email, production });
  return stack;
}

if (require.main === module) staging(new cdk.App());
module.exports = staging;
