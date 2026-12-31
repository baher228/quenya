const test = require('node:test');
const assert = require('node:assert/strict');
const { App } = require('aws-cdk-lib');
const { Template, Match } = require('aws-cdk-lib/assertions');
const staging = require('./stack');

test('isolated rehearsal has no ingress, NAT, running apps or timers', () => {
  const stack = staging(new App());
  assert.equal(stack.region, 'eu-west-2');
  const t = Template.fromStack(stack);
  for (const type of ['EC2::NatGateway', 'EC2::Instance', 'EC2::SecurityGroupIngress',
    'ECS::Service', 'Scheduler::Schedule']) t.resourceCountIs('AWS::' + type, 0);
  t.hasResourceProperties('AWS::RDS::DBInstance', {
    DBName: 'quenya_rehearsal', MultiAZ: true, StorageEncrypted: true,
    PubliclyAccessible: false, DeletionProtection: true, BackupRetentionPeriod: 14,
  });
  t.hasResourceProperties('AWS::S3::Bucket', {
    PublicAccessBlockConfiguration: {
      BlockPublicAcls: true, BlockPublicPolicy: true,
      IgnorePublicAcls: true, RestrictPublicBuckets: true,
    },
  });
  t.hasResourceProperties('AWS::Budgets::Budget', {
    Budget: { CostTypes: { IncludeCredit: false } },
    NotificationsWithSubscribers: Match.arrayWith([Match.objectLike({
      Notification: Match.objectLike({ NotificationType: 'FORECASTED', Threshold: 600 }),
    })]),
  });
});

test('temporary tunnel permits only security group access to the database', () => {
  const t = Template.fromStack(staging(new App({ context: { tunnel: 'yes', postgres: '16' } })));
  t.hasResourceProperties('AWS::RDS::DBInstance', { EngineVersion: '16' });
  t.resourceCountIs('AWS::EC2::SecurityGroupIngress', 1);
  t.hasResourceProperties('AWS::EC2::SecurityGroupIngress', {
    IpProtocol: 'tcp', SourceSecurityGroupId: Match.anyValue(),
    CidrIp: Match.absent(), FromPort: { 'Fn::GetAtt': [Match.anyValue(), 'Endpoint.Port'] },
  });
  for (const sg of Object.values(t.findResources('AWS::EC2::SecurityGroup'))) {
    assert.equal(sg.Properties.SecurityGroupIngress, undefined);
  }
});

test('the staging API never starts claims or timers', () => {
  const t = Template.fromStack(staging(new App({ context: { phase: 'api' } })));
  t.resourceCountIs('AWS::ECS::Service', 2);
  t.hasResourceProperties('AWS::ECS::Service', { DesiredCount: 0 });
  t.resourceCountIs('AWS::Scheduler::Schedule', 4);
  for (const s of Object.values(t.findResources('AWS::Scheduler::Schedule'))) {
    assert.equal(s.Properties.State, 'DISABLED');
  }
  t.hasResourceProperties('AWS::ElasticLoadBalancingV2::Listener', { Port: 443, Protocol: 'HTTPS' });
  t.hasResourceProperties('AWS::ElasticLoadBalancingV2::TargetGroup', { HealthCheckPath: '/api/ready' });
  const defs = Object.values(t.findResources('AWS::ECS::TaskDefinition'));
  assert.equal(defs.length, 7);
  for (const def of defs) {
    const container = def.Properties.ContainerDefinitions[0];
    assert.equal(container.StopTimeout, 120);
    assert.equal(container.Secrets[0].Name, 'QUENYA_SETTINGS');
    assert.match(JSON.stringify(container.Image), /@/);
    assert.equal(container.Environment.find(e => e.Name === 'QUENYA_OPEN_SIGNUP').Value, '0');
  }
});

test('live requires an explicit drain and production stack', () => {
  for (const context of [{ phase: 'live' }, { phase: 'live', stage: 'production' }]) {
    assert.throws(() => staging(new App({ context })), /VPS drain/);
  }
  const t = Template.fromStack(staging(new App({
    context: { phase: 'live', stage: 'production', writers: 'vps-drained' },
  })));
  t.hasResourceProperties('AWS::RDS::DBInstance', { DBName: 'quenya_live' });
  t.hasResourceProperties('AWS::ApplicationAutoScaling::ScalableTarget', { MaxCapacity: 6 });
  t.hasResourceProperties('AWS::ECS::Service', { DesiredCount: 1 });
  t.resourceCountIs('AWS::Logs::MetricFilter', 5);
  for (const s of Object.values(t.findResources('AWS::Scheduler::Schedule'))) {
    assert.equal(s.Properties.State, 'ENABLED');
  }
  const tasks = JSON.stringify(t.findResources('AWS::ECS::TaskDefinition'));
  assert.match(tasks, /"upload_deletions"/);
  assert.doesNotMatch(tasks, /"retention"/);
});

test('origin proxy forwards the client and keeps redirects private', async t => {
  const {default: proxy} = await import('./origin.mjs');
  process.env.QUENYA_ORIGIN_TOKEN = 'a'.repeat(40);
  process.env.QUENYA_AWS_ORIGIN = 'https://example.invalid';
  t.mock.method(global, 'fetch', async (url, opts) => {
    assert.equal(url.hostname, 'example.invalid');
    assert.equal(opts.redirect, 'manual');
    assert.equal(opts.headers.get('x-quenya-client'), '192.0.2.1');
    assert.equal(opts.headers.get('x-quenya-origin'), 'a'.repeat(40));
    assert.equal(opts.headers.get('x-real-ip'), null);
    return new Response(null, {status: 302, headers: {location: '/next'}});
  });
  const res = await proxy(new Request('https://app.invalid//elsewhere.invalid/x', {
    headers: {'x-vercel-forwarded-for': '192.0.2.1', 'x-real-ip': 'untrusted'},
  }));
  assert.equal(res.status, 302);
  assert.equal(res.headers.get('cache-control'), 'private, no-store');
});

test('origin proxy streams POST bodies without changing the payload', async t => {
  const {default: proxy} = await import('./origin.mjs');
  process.env.QUENYA_ORIGIN_TOKEN = 'a'.repeat(40);
  process.env.QUENYA_AWS_ORIGIN = 'https://example.invalid';
  t.mock.method(global, 'fetch', async (url, opts) => {
    const forwarded = new Request(url, opts);
    assert.equal(forwarded.method, 'POST');
    assert.equal(forwarded.url, 'https://example.invalid/api/waitlist');
    assert.equal(forwarded.headers.get('content-type'), 'application/json');
    return new Response(forwarded.body);
  });
  const body = JSON.stringify({email: 'test@example.invalid'});
  const res = await proxy(new Request('https://preview.invalid/api/waitlist', {
    method: 'POST', body,
    headers: {'x-vercel-forwarded-for': '192.0.2.1', 'content-type': 'application/json'},
  }));
  assert.equal(await res.text(), body);
});

test('deployment copies preserve unrelated routing and fail on a second conversion', () => {
  const fs = require('node:fs');
  const path = require('node:path');
  const cp = require('node:child_process');
  for (const site of ['frontend', 'marketing']) {
    const dir = fs.mkdtempSync(path.join(require('node:os').tmpdir(), 'quenya-test-'));
    const file = path.join(dir, 'vercel.json');
    fs.copyFileSync(path.join(__dirname, '../..', site, 'vercel.json'), file);
    const run = () => cp.spawnSync(process.execPath, [path.join(__dirname, 'routes.mjs'), site, dir]);
    assert.equal(run().status, 0);
    assert.equal(JSON.parse(fs.readFileSync(file)).rewrites.length, 1);
    const proxy = fs.readFileSync(path.join(dir, 'middleware.js'), 'utf8');
    assert.equal(proxy, fs.readFileSync(path.join(__dirname, '../..', site, 'middleware.js'), 'utf8').replaceAll('\r\n', '\n'));
    assert.match(proxy, /runtime: "nodejs", matcher:/);
    assert.notEqual(run().status, 0);
    fs.unlinkSync(file);
    fs.unlinkSync(path.join(dir, 'middleware.js'));
    fs.rmdirSync(dir);
  }
});

test('console rehearsal binds scoped access and budget before RDS', () => {
  const render = require('./console');
  assert.throws(() => render({ phase: 'live' }), /Rehearsal phases/);
  const template = render({ tunnel: 'yes' });
  const resources = Object.values(template.Resources);
  const db = resources.find(r => r.Type === 'AWS::RDS::DBInstance');
  assert.equal(db.Properties.EngineVersion, '17.11');
  assert.ok(db.DependsOn.includes('OperatorAccess'));
  assert.ok(db.DependsOn.includes('GrossAccountSpend'));
  const access = template.Resources.RehearsalAccess.Properties;
  assert.equal(access.Name, 'QuenyaRehearsalOperator');
  assert.deepEqual(template.Resources.OperatorAccess.Properties.PrincipalId, {Ref:'OperatorId'});
  for (const rule of access.InlinePolicy.Statement) {
    assert.equal(rule.Condition.StringEquals['aws:RequestedRegion'], 'eu-west-2');
    assert.ok(rule.Action.every(action => !action.includes('*')));
    if (rule.Resource === '*') assert.deepEqual(rule.Action, ['ecr:GetAuthorizationToken']);
  }
  const code = resources.find(r => r.Type === 'AWS::Lambda::Function').Properties.Code;
  assert.doesNotThrow(() => new Function(code.ZipFile));
  assert.doesNotMatch(JSON.stringify(template), /BootstrapVersion|cdk-hnb659fds-assets/);
});

test('production console isolates deployment access and keeps writers off until drain', () => {
  const render = require('./console');
  assert.throws(() => render({ stage: 'production', phase: 'live' }), /VPS drain/);
  const template = render({ stage: 'production', phase: 'api', tunnel: 'yes' });
  const { ProductionAccess, OperatorAccess } = template.Resources;
  assert.equal(ProductionAccess.Properties.Name, 'QuenyaProductionOperator');
  assert.deepEqual(OperatorAccess.Properties.PermissionSetArn,
    { 'Fn::GetAtt': ['ProductionAccess', 'PermissionSetArn'] });
  const policy = JSON.stringify(ProductionAccess.Properties.InlinePolicy);
  assert.ok(policy.includes('QuenyaProduction/settings-??????'));
  assert.doesNotMatch(policy, /QuenyaRehearsal/);
  const byType = type => Object.values(template.Resources)
    .filter(r => r.Type === 'AWS::' + type).map(r => r.Properties);
  assert.equal(byType('RDS::DBInstance')[0].DBName, 'quenya_live');
  const [launch] = byType('EC2::LaunchTemplate');
  assert.equal(launch.LaunchTemplateName, undefined);
  assert.equal(launch.LaunchTemplateData.MetadataOptions.HttpTokens, 'required');
  assert.ok(byType('EC2::Instance')[0].LaunchTemplate.LaunchTemplateId.Ref);
  assert.deepEqual(byType('ECS::Service').map(s => s.DesiredCount).sort(), [0, 2]);
  assert.equal(byType('Scheduler::Schedule').length, 4);
  for (const schedule of byType('Scheduler::Schedule')) assert.equal(schedule.State, 'DISABLED');
});
