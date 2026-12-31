const fs = require('node:fs');
const path = require('node:path');

function web(certificate, operator) {
  if (!/^arn:aws:acm:us-east-1:\d{12}:certificate\/[a-f0-9-]{36}$/.test(certificate) ||
      !/^arn:aws:iam::\d{12}:role\/aws-reserved\/sso.amazonaws.com\/eu-west-2\/AWSReservedSSO_QuenyaProductionOperator_[a-f0-9]{16}$/.test(operator))
    throw Error('Expected CloudFront certificate and production operator');
  const get = (id, field) => ({'Fn::GetAtt': [id, field]});
  const sub = value => ({'Fn::Sub': value});
  const resource = (Type, Properties) => ({Type: 'AWS::' + Type, Properties});
  const base = {
    ViewerProtocolPolicy: 'redirect-to-https', Compress: true,
    FunctionAssociations: [{EventType: 'viewer-request', FunctionARN: get('Viewer', 'FunctionARN')}],
  };
  const api = PathPattern => ({
    ...base, PathPattern, TargetOriginId: 'api',
    AllowedMethods: ['GET','HEAD','OPTIONS','POST','PUT','PATCH','DELETE'],
    CachePolicyId: '4135ea2d-6df8-44a3-9df3-4b5a84be39ad',
    OriginRequestPolicyId: 'b689b0a8-53d0-40ab-baf2-68738e2966ac',
    ResponseHeadersPolicyId: PathPattern === '/img/*' ? undefined : {Ref: 'PrivateHeaders'},
  });
  const sites = resource('S3::Bucket', {
    BucketName: sub('quenya-sites-${AWS::AccountId}-${AWS::Region}'),
    VersioningConfiguration: {Status:'Enabled'},
    LifecycleConfiguration: {Rules:[{Status:'Enabled',NoncurrentVersionExpiration:{NoncurrentDays:30}}]},
    PublicAccessBlockConfiguration: {
      BlockPublicAcls:true,BlockPublicPolicy:true,IgnorePublicAcls:true,RestrictPublicBuckets:true,
    },
  });
  const headers = (Name, Items) => resource('CloudFront::ResponseHeadersPolicy', {
    ResponseHeadersPolicyConfig: {Name, CustomHeadersConfig: {Items:Items.map(([Header,Value])=>({Header,Value,Override:true}))}},
  });
  const files = ['frontend','marketing'].map(dir=>sub('arn:aws:s3:::${Sites}/'+dir+'/*'));
  return {Description:'Quenya websites and authenticated London API ingress',Resources:{
    Sites: {...sites,DeletionPolicy:'RetainExceptOnCreate',UpdateReplacePolicy:'Retain'},
    Access: resource('CloudFront::OriginAccessControl',{OriginAccessControlConfig:{
      Name:'QuenyaWebAssets',OriginAccessControlOriginType:'s3',SigningBehavior:'always',SigningProtocol:'sigv4',
    }}),
    Viewer: resource('CloudFront::Function',{
      Name:'QuenyaWebRouter',AutoPublish:true,
      FunctionConfig:{Runtime:'cloudfront-js-2.0',Comment:'Route app and public website'},
      FunctionCode:fs.readFileSync(path.join(__dirname,'viewer.js'),'utf8'),
    }),
    StaticHeaders:resource('CloudFront::ResponseHeadersPolicy',{ResponseHeadersPolicyConfig:{
      Name:'QuenyaStatic',SecurityHeadersConfig:{
        ContentTypeOptions:{Override:true},ReferrerPolicy:{Override:true,ReferrerPolicy:'strict-origin-when-cross-origin'},
      },
    }}),
    PrivateHeaders:headers('QuenyaPrivate',[['Cache-Control','private, no-store']]),
    Edge:resource('CloudFront::Distribution',{DistributionConfig:{
      Enabled:true,IPV6Enabled:true,HttpVersion:'http2and3',PriceClass:'PriceClass_100',
      Aliases:['app.quenya.co.uk','quenya.co.uk','www.quenya.co.uk'],
      ViewerCertificate:{AcmCertificateArn:certificate,SslSupportMethod:'sni-only',MinimumProtocolVersion:'TLSv1.2_2021'},
      Origins:[
        {Id:'web',DomainName:get('Sites','RegionalDomainName'),OriginAccessControlId:{Ref:'Access'},S3OriginConfig:{OriginAccessIdentity:''}},
        {Id:'api',DomainName:'origin.quenya.co.uk',
          CustomOriginConfig:{OriginProtocolPolicy:'https-only',OriginSSLProtocols:['TLSv1.2'],OriginReadTimeout:120},
          OriginCustomHeaders:[{HeaderName:'X-Quenya-Origin',HeaderValue:'{{resolve:secretsmanager:QuenyaProduction/settings:SecretString:ORIGIN_TOKEN}}'}]},
      ],
      DefaultCacheBehavior:{...base,TargetOriginId:'web',CachePolicyId:'658327ea-f89d-4fab-a63d-7e88639e58f6',ResponseHeadersPolicyId:{Ref:'StaticHeaders'}},
      CacheBehaviors:['/api/*','/img/*','/internal/*'].map(api),
    }}),
    Policy:resource('S3::BucketPolicy',{Bucket:{Ref:'Sites'},PolicyDocument:{Version:'2012-10-17',Statement:[
      {Effect:'Allow',Principal:{Service:'cloudfront.amazonaws.com'},Action:'s3:GetObject',Resource:files,
       Condition:{StringEquals:{'AWS:SourceArn':sub('arn:aws:cloudfront::${AWS::AccountId}:distribution/${Edge}')}}},
      {Effect:'Allow',Principal:{AWS:operator},Action:['s3:GetObject','s3:PutObject'],Resource:files},
    ]}}),
  },Outputs:{Domain:{Value:get('Edge','DomainName')},Bucket:{Value:{Ref:'Sites'}}}};
}
module.exports = web;
if (require.main === module) console.log(JSON.stringify(web(...process.argv.slice(2))));
