import request from '../../../vendor/data-provider/src/request';
import * as endpoints from '../../../vendor/data-provider/src/api-endpoints';
import { logout } from '../../../vendor/data-provider/src/data-service';

const csrfRefreshEndpoint = '/api/auth/csrf/refresh';

describe('logout CSRF recovery', () => {
  let post: jest.SpyInstance;

  beforeEach(() => {
    document.cookie = 'csrf_token=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/';
    post = jest.spyOn(request, 'post').mockResolvedValue({} as never);
  });

  afterEach(() => {
    post.mockRestore();
  });

  it('refreshes the CSRF cookie before logout when an existing session has none', async () => {
    await logout();

    expect(post).toHaveBeenNthCalledWith(1, csrfRefreshEndpoint);
    expect(post).toHaveBeenNthCalledWith(2, endpoints.logout());
  });

  it('does not refresh an already available CSRF cookie', async () => {
    document.cookie = 'csrf_token=current-token; path=/';

    await logout();

    expect(post).toHaveBeenCalledTimes(1);
    expect(post).toHaveBeenCalledWith(endpoints.logout());
  });
});
