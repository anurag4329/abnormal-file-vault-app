from django.test import TestCase, RequestFactory, override_settings
from django.http import JsonResponse
from unittest.mock import Mock, patch
from files.middleware import UserIdentificationMiddleware, RateLimitMiddleware
from files.models import RateLimitTracker


class UserIdentificationMiddlewareTest(TestCase):
    def setUp(self):
        """Set up test data for middleware tests."""
        self.factory = RequestFactory()
        self.get_response = Mock(return_value=JsonResponse({'test': 'response'}))
        self.middleware = UserIdentificationMiddleware(self.get_response)

    def test_middleware_adds_user_id_to_request(self):
        """Test that middleware adds user_id to request object."""
        request = self.factory.get('/api/files/', HTTP_USERID='test_user')
        
        response = self.middleware(request)
        
        # Check that user_id was added to request
        self.assertEqual(request.user_id, 'test_user')
        
        # Check that get_response was called
        self.get_response.assert_called_once_with(request)

    def test_middleware_missing_userid_header(self):
        """Test that middleware returns 400 when UserId header is missing."""
        request = self.factory.get('/api/files/')  # No UserId header
        
        response = self.middleware(request)
        
        # Should return 400 Bad Request
        self.assertEqual(response.status_code, 400)
        
        # Check error message
        response_data = response.json() if hasattr(response, 'json') else response.content
        self.assertIn('UserId header is required', str(response_data))
        
        # get_response should not be called
        self.get_response.assert_not_called()

    def test_middleware_empty_userid_header(self):
        """Test that middleware returns 400 when UserId header is empty."""
        request = self.factory.get('/api/files/', HTTP_USERID='')
        
        response = self.middleware(request)
        
        self.assertEqual(response.status_code, 400)
        
        # Check error message
        response_data = response.json() if hasattr(response, 'json') else response.content
        self.assertIn('UserId header is required', str(response_data))
        
        self.get_response.assert_not_called()

    def test_middleware_whitespace_userid_header(self):
        """Test that middleware returns 400 when UserId header contains only whitespace."""
        request = self.factory.get('/api/files/', HTTP_USERID='   ')
        
        response = self.middleware(request)
        
        self.assertEqual(response.status_code, 400)
        self.get_response.assert_not_called()

    def test_middleware_preserves_userid_case(self):
        """Test that middleware preserves the case of user ID."""
        request = self.factory.get('/api/files/', HTTP_USERID='TestUser123')
        
        response = self.middleware(request)
        
        self.assertEqual(request.user_id, 'TestUser123')

    def test_middleware_handles_special_characters(self):
        """Test that middleware handles special characters in user ID."""
        user_id = 'user@example.com'
        request = self.factory.get('/api/files/', HTTP_USERID=user_id)
        
        response = self.middleware(request)
        
        self.assertEqual(request.user_id, user_id)

    def test_middleware_different_http_methods(self):
        """Test that middleware works with different HTTP methods."""
        test_methods = [
            ('GET', self.factory.get),
            ('POST', self.factory.post),
            ('PUT', self.factory.put),
            ('DELETE', self.factory.delete),
            ('PATCH', self.factory.patch)
        ]
        
        for method_name, method_func in test_methods:
            with self.subTest(method=method_name):
                request = method_func('/api/files/', HTTP_USERID='test_user')
                response = self.middleware(request)
                self.assertEqual(request.user_id, 'test_user')


class RateLimitMiddlewareTest(TestCase):
    def setUp(self):
        """Set up test data for rate limit middleware tests."""
        self.factory = RequestFactory()
        self.get_response = Mock(return_value=JsonResponse({'test': 'response'}))
        self.middleware = RateLimitMiddleware(self.get_response)

    @override_settings(RATE_LIMIT_MAX_CALLS=2, RATE_LIMIT_TIME_WINDOW=1)
    def test_rate_limit_within_limits(self):
        """Test that requests within rate limits are allowed."""
        request = self.factory.get('/api/files/')
        request.user_id = 'test_user'  # Simulate UserIdentificationMiddleware
        
        # First request should pass
        response = self.middleware(request)
        
        self.assertEqual(response.status_code, 200)
        self.get_response.assert_called_with(request)

    @override_settings(RATE_LIMIT_MAX_CALLS=2, RATE_LIMIT_TIME_WINDOW=1)
    def test_rate_limit_exceeds_limits(self):
        """Test that requests exceeding rate limits are blocked."""
        request = self.factory.get('/api/files/')
        request.user_id = 'test_user'
        
        # Make requests to exceed limit
        self.middleware(request)  # 1st request
        self.middleware(request)  # 2nd request
        response = self.middleware(request)  # 3rd request - should be blocked
        
        self.assertEqual(response.status_code, 429)
        
        response_data = response.json() if hasattr(response, 'json') else response.content
        self.assertIn('Call Limit Reached', str(response_data))

    @override_settings(RATE_LIMIT_MAX_CALLS=2, RATE_LIMIT_TIME_WINDOW=1)
    def test_rate_limit_per_user_isolation(self):
        """Test that rate limiting is applied per user."""
        # User 1 makes requests
        request1 = self.factory.get('/api/files/')
        request1.user_id = 'user1'
        
        self.middleware(request1)  # 1st request for user1
        self.middleware(request1)  # 2nd request for user1
        response1 = self.middleware(request1)  # 3rd request - should be blocked
        
        self.assertEqual(response1.status_code, 429)
        
        # User 2 should still be able to make requests
        request2 = self.factory.get('/api/files/')
        request2.user_id = 'user2'
        
        response2 = self.middleware(request2)  # 1st request for user2
        self.assertEqual(response2.status_code, 200)

    def test_rate_limit_missing_user_id(self):
        """Test behavior when user_id is not set on request (should not happen in practice)."""
        request = self.factory.get('/api/files/')
        # No user_id set (UserIdentificationMiddleware should have set this)
        
        # Should allow request through (graceful handling)
        response = self.middleware(request)
        self.assertEqual(response.status_code, 200)

    @override_settings(RATE_LIMIT_MAX_CALLS=3, RATE_LIMIT_TIME_WINDOW=2)
    def test_rate_limit_custom_settings(self):
        """Test rate limiting with custom settings."""
        request = self.factory.get('/api/files/')
        request.user_id = 'test_user'
        
        # Should allow 3 requests
        for i in range(3):
            response = self.middleware(request)
            self.assertEqual(response.status_code, 200)
        
        # 4th request should be blocked
        response = self.middleware(request)
        self.assertEqual(response.status_code, 429)

    @override_settings(RATE_LIMIT_MAX_CALLS=2, RATE_LIMIT_TIME_WINDOW=1)
    def test_rate_limit_different_endpoints(self):
        """Test that rate limiting tracks different endpoints."""
        # Test with GET request
        get_request = self.factory.get('/api/files/')
        get_request.user_id = 'test_user'
        
        # Test with POST request
        post_request = self.factory.post('/api/files/')
        post_request.user_id = 'test_user'
        
        # Each endpoint type should have its own rate limit
        self.middleware(get_request)   # GET 1
        self.middleware(get_request)   # GET 2
        self.middleware(post_request)  # POST 1
        self.middleware(post_request)  # POST 2
        
        # Both should now be rate limited
        get_response = self.middleware(get_request)   # GET 3 - blocked
        post_response = self.middleware(post_request) # POST 3 - blocked
        
        self.assertEqual(get_response.status_code, 429)
        self.assertEqual(post_response.status_code, 429)

    @override_settings(RATE_LIMIT_MAX_CALLS=2, RATE_LIMIT_TIME_WINDOW=1)
    @patch('files.models.RateLimitTracker.record_call')
    def test_rate_limit_records_calls(self, mock_record_call):
        """Test that rate limiting properly records API calls."""
        request = self.factory.get('/api/files/')
        request.user_id = 'test_user'
        
        response = self.middleware(request)
        
        # Should record the call when within limits
        mock_record_call.assert_called_with(
            user_id='test_user',
            endpoint='GET:/api/files/'
        )

    @override_settings(RATE_LIMIT_MAX_CALLS=1, RATE_LIMIT_TIME_WINDOW=1)
    @patch('files.models.RateLimitTracker.record_call')
    @patch('files.models.RateLimitTracker.is_rate_limited')
    def test_rate_limit_does_not_record_blocked_calls(self, mock_is_rate_limited, mock_record_call):
        """Test that blocked calls are not recorded."""
        request = self.factory.get('/api/files/')
        request.user_id = 'test_user'
        
        # First call should not be rate limited
        mock_is_rate_limited.return_value = False
        self.middleware(request)
        self.assertEqual(mock_record_call.call_count, 1)
        
        # Second call should be blocked and not recorded
        mock_record_call.reset_mock()
        mock_is_rate_limited.return_value = True  # Simulate rate limit exceeded
        response = self.middleware(request)
        
        self.assertEqual(response.status_code, 429)
        mock_record_call.assert_not_called()

    def test_rate_limit_endpoint_generation(self):
        """Test that endpoint strings are generated correctly."""
        test_cases = [
            ('/api/files/', 'GET', 'GET:/api/files/'),
            ('/api/files/123/', 'DELETE', 'DELETE:/api/files/123/'),
            ('/api/files/storage_stats/', 'GET', 'GET:/api/files/storage_stats/'),
            ('/api/files/', 'POST', 'POST:/api/files/'),
        ]
        
        for path, method, expected_endpoint in test_cases:
            with self.subTest(path=path, method=method):
                request = getattr(self.factory, method.lower())(path)
                request.user_id = 'test_user'
                
                with patch('files.models.RateLimitTracker.is_rate_limited', return_value=False):
                    with patch('files.models.RateLimitTracker.record_call') as mock_record:
                        self.middleware(request)
                        mock_record.assert_called_with(
                            user_id='test_user',
                            endpoint=expected_endpoint
                        )

    @override_settings(RATE_LIMIT_MAX_CALLS=2, RATE_LIMIT_TIME_WINDOW=1)
    def test_rate_limit_response_format(self):
        """Test the format of rate limit response."""
        request = self.factory.get('/api/files/')
        request.user_id = 'test_user'
        
        # Exceed rate limit
        self.middleware(request)
        self.middleware(request)
        response = self.middleware(request)
        
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response['Content-Type'], 'application/json')
        
        # Parse response content as JSON
        import json
        response_data = json.loads(response.content.decode())
        self.assertIn('error', response_data)
        self.assertIn('Call Limit Reached', response_data['error'])
        self.assertIn('2 calls per 1 seconds', response_data['error'])

    def test_middleware_order_dependency(self):
        """Test that rate limit middleware works correctly with user identification."""
        # Simulate the full middleware stack
        user_middleware = UserIdentificationMiddleware(self.get_response)
        rate_middleware = RateLimitMiddleware(user_middleware)
        
        request = self.factory.get('/api/files/', HTTP_USERID='test_user')
        
        # This should work: Rate limit middleware -> User identification -> Response
        response = rate_middleware(request)
        
        self.assertEqual(response.status_code, 200)
        self.assertEqual(request.user_id, 'test_user') 