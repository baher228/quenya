const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const {Resources:r} = require('./web')(
  'arn:aws:acm:us-east-1:123456789012:certificate/00000000-0000-0000-0000-000000000000',
  'arn:aws:iam::123456789012:role/aws-reserved/sso.amazonaws.com/eu-west-2/AWSReservedSSO_QuenyaProductionOperator_0123456789abcdef'
);
const handler = vm.runInNewContext(r.Viewer.Properties.FunctionCode + '\nhandler');
const route = (host, uri) => handler({viewer:{ip:'192.0.2.1'}, request:{
  uri, querystring:{q:{value:'a%20b'}},headers:{host:{value:host},
    'x-quenya-client':{value:'spoof'},'x-quenya-origin':{value:'spoof'},authorization:{value:'Bearer sample'}}
}});
const app='app.quenya.co.uk', site='quenya.co.uk';

test('separate cache paths and preserve SPA deep links, privacy and redirects',()=>{
  for (const path of ['/','/open','/admin','/open/abc']) assert.equal(route(app,path).uri,'/frontend/index.html');
  assert.equal(route(site,'/').uri,'/marketing/index.html');
  assert.equal(route(site,'/privacy').uri,'/marketing/privacy/index.html');
  assert.equal(route(app,'/assets/test.js').uri,'/frontend/assets/test.js');
  assert.equal(route('www.'+site,'/privacy').headers.location.value,'https://quenya.co.uk/privacy?q=a%20b');
  assert.equal(route('unknown','/').statusCode,403);
});

test('private routes bypass caching and replace untrusted forwarding headers',()=>{
  for (const path of ['/img/test','/api/items','/internal/vinted/search']) {
    const result=route(app,path);
    assert.equal(result.uri,path);
    assert.equal(result.headers['x-quenya-client'].value,'192.0.2.1');
    assert.equal(result.headers['x-quenya-origin'],undefined);
    assert.equal(result.headers.authorization.value,'Bearer sample');
    assert.equal(route(site,path).statusCode,404);
  }
  for(const path of ['/api/waitlist','/api/featured-outfits']) assert.equal(route(site,path).uri,path);
  const config=r.Edge.Properties.DistributionConfig;
  for(const behavior of config.CacheBehaviors) {
    assert.equal(behavior.CachePolicyId,'4135ea2d-6df8-44a3-9df3-4b5a84be39ad');
    assert.equal(behavior.TargetOriginId,'api');
  }
  assert.ok(Object.values(r.Sites.Properties.PublicAccessBlockConfiguration).every(Boolean));
});
