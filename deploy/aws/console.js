const fs = require('node:fs');
const path = require('node:path');
const cdk = require('aws-cdk-lib');
const staging = require('./stack');

function render({ phase = 'data', tunnel = 'no', postgres = '17.11', stage = 'rehearsal', writers } = {}) {
  const production = stage === 'production';
  if (!production && phase === 'live') throw Error('Rehearsal phases only');
  const access = production ? 'ProductionAccess' : 'RehearsalAccess';
  const app = new cdk.App({ context: {
    phase, tunnel, postgres, stage, writers, '@aws-cdk/aws-ec2:restrictDefaultSecurityGroup': true,
  } });
  const stack = staging(app);
  const assembly = app.synth();
  const template = assembly.getStackByName(stack.stackName).template;
  const resources = template.Resources;
  function single(type) {
    const matches = Object.keys(resources).filter(k => resources[k].Type === 'AWS::' + type);
    if (matches.length !== 1) throw Error('Unexpected resources for ' + type);
    return matches[0];
  }
  // Bundle CDK's single security-group provider for a console without a bootstrap bucket.
  const fn = resources[single('Lambda::Function')].Properties;
  const asset = fn.Code.S3Key.replace(/\.zip$/, '');
  if (!/^[a-f0-9]{64}$/.test(asset) || !fn.Description.includes('default security group')) {
    throw Error('Review changed CDK asset');
  }
  const load = name => fs.readFileSync(path.join(assembly.directory, 'asset.' + asset, name), 'utf8');
  const wrapper = load('__entrypoint__.js');
  const call = 'require(exports.external.userHandlerIndex).handler';
  if (!wrapper.includes(call)) throw Error('Unexpected CDK provider');
  fn.Code = { ZipFile: 'const provider = (()=>{const module={exports:{}};\n' +
    load('index.js') + '\nreturn module.exports;})();\n' + wrapper.replace(call,'provider.handler') };
  fn.Handler = 'index.handler';
  delete template.Parameters.BootstrapVersion;
  delete template.Rules.CheckBootstrapVersion;
  if (Object.keys(template.Rules).length === 0) delete template.Rules;
  const ref = Ref => ({ Ref });
  const get = (k, a) => ({ 'Fn::GetAtt': [k, a] });
  const sub = expr => ({ 'Fn::Sub': expr });
  const region = {StringEquals:{'aws:RequestedRegion':'eu-west-2'}};
  const allow = (Action, Resource) => ({Effect:'Allow',Action,Resource,Condition:region});
  const bucket = get(single('S3::Bucket'), 'Arn');
  const statements = [
    allow(['cloudformation:DescribeStacks','cloudformation:ListStackResources'],ref('AWS::StackId')),
    allow(['ecr:GetAuthorizationToken'],'*'),
    allow(['ecr:BatchCheckLayerAvailability','ecr:InitiateLayerUpload','ecr:UploadLayerPart',
      'ecr:CompleteLayerUpload','ecr:PutImage','ecr:DescribeImages','ecr:DescribeImageScanFindings',
      'ecr:BatchGetImage','ecr:GetDownloadUrlForLayer'],get(single('ECR::Repository'),'Arn')),
    allow(['s3:ListBucket','s3:GetBucketLocation'],bucket),
    allow(['s3:GetObject','s3:PutObject','s3:AbortMultipartUpload'],
      ['display','uploads'].map(prefix=>({'Fn::Join':['',[bucket,'/'+prefix+'/*']]}))),
    allow(['secretsmanager:DescribeSecret','secretsmanager:GetSecretValue'],ref(single('SecretsManager::Secret'))),
    allow(['secretsmanager:CreateSecret','secretsmanager:PutSecretValue','secretsmanager:DescribeSecret'],
      sub('arn:aws:secretsmanager:eu-west-2:${AWS::AccountId}:secret:' + stack.stackName + '/settings-??????')),
  ];
  if (tunnel === 'yes') {
    const instance = single('EC2::Instance');
    statements.push(allow(['ssm:StartSession'],[
      sub('arn:aws:ec2:eu-west-2:${AWS::AccountId}:instance/${'+instance+'}'),
      'arn:aws:ssm:eu-west-2::document/AWS-StartPortForwardingSessionToRemoteHost',
    ]));
  }
  template.Parameters.DirectoryInstance = { Type:'String', AllowedPattern:'arn:aws:sso:::instance/ssoins-[a-f0-9]{16}' };
  template.Parameters.OperatorId = { Type:'String', AllowedPattern:'[a-f0-9-]{36,47}' };
  const InstanceArn = ref('DirectoryInstance');
  resources[access] = { Type:'AWS::SSO::PermissionSet', Properties:{
    InstanceArn, Name:stack.stackName + 'Operator', SessionDuration:'PT2H',
    InlinePolicy:{ Version:'2012-10-17',Statement:statements },
  }};
  resources.OperatorAccess = { Type:'AWS::SSO::Assignment', Properties:{
    InstanceArn,PermissionSetArn:get(access,'PermissionSetArn'),
    PrincipalId:ref('OperatorId'),PrincipalType:'USER',TargetId:ref('AWS::AccountId'),TargetType:'AWS_ACCOUNT',
  }};
  resources[single('RDS::DBInstance')].DependsOn = [
    ...[].concat(resources[single('RDS::DBInstance')].DependsOn || []),'OperatorAccess','GrossAccountSpend',
  ];
  if (/BootstrapVersion|cdk-hnb659fds-assets|AWS::S3::Object/.test(JSON.stringify(template))) {
    throw Error('Unresolved asset');
  }
  return template;
}
module.exports = render;
if (require.main === module) {
  const [phase,tunnel,postgres,stage,writers] = process.argv.slice(2);
  const template = render({phase,tunnel,postgres,stage,writers});
  const name = stage === 'production' ? 'QuenyaProduction' : 'QuenyaRehearsal';
  fs.mkdirSync('cdk.out', {recursive:true});
  fs.writeFileSync('cdk.out/' + name + '.console.json', JSON.stringify(template, null, 2));
}
