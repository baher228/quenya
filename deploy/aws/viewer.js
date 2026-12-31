function handler(event) {
  var request = event.request;
  var headers = request.headers;
  var host = headers.host.value;
  var uri = request.uri;
  if (host === 'www.quenya.co.uk') {
    var query = [];
    Object.keys(request.querystring).forEach(function (name) {
      var field = request.querystring[name];
      (field.multiValue || [field]).forEach(function (item) {
        query.push(name + '=' + item.value);
      });
    });
    return {statusCode: 308, headers: {location: {
      value: 'https://quenya.co.uk' + uri + (query.length ? '?' + query.join('&') : '')
    }}};
  }
  var app = host === 'app.quenya.co.uk';
  if (!app && host !== 'quenya.co.uk') return {statusCode: 403};
  if (/^\/(api|img|internal)\//.test(uri)) {
    if (!app && uri !== '/api/waitlist' && uri !== '/api/featured-outfits') return {statusCode: 404};
    if (uri.indexOf('/internal/') === 0 && uri !== '/internal/vinted/search') return {statusCode: 404};
    delete headers['x-quenya-origin'];
    headers['x-quenya-client'] = {value: event.viewer.ip};
    return request;
  }
  if (app) {
    if (!/^\/(assets\/|icons\/|favicon\.ico$|\.well-known\/)/.test(uri)) uri = '/index.html';
  } else if (uri === '/' || uri === '/privacy' || uri === '/privacy/') {
    uri = uri === '/' ? '/index.html' : '/privacy/index.html';
  }
  request.uri = (app ? '/frontend' : '/marketing') + uri;
  return request;
}
