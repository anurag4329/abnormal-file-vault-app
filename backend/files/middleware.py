from django.http import JsonResponse
from django.utils.deprecation import MiddlewareMixin
from django.conf import settings
from .models import RateLimitTracker
import json

class UserIdentificationMiddleware(MiddlewareMixin):
    """Middleware to extract and validate UserId from headers"""
    
    def process_request(self, request):
        # Extract UserId from headers
        user_id = request.META.get('HTTP_USERID')
        
        # Check if this is a files API endpoint
        if request.path.startswith('/api/files/'):
            if not user_id or not user_id.strip():
                return JsonResponse(
                    {'error': 'UserId header is required'}, 
                    status=400
                )
            
            # Store user_id in request for easy access
            request.user_id = user_id
        
        return None

class RateLimitMiddleware(MiddlewareMixin):
    """Middleware to enforce rate limiting per user"""
    
    def __init__(self, get_response):
        self.get_response = get_response
        super().__init__(get_response)
    
    def process_request(self, request):
        # Only apply rate limiting to API endpoints
        if not request.path.startswith('/api/files/'):
            return None
        
        user_id = getattr(request, 'user_id', None)
        if not user_id:
            return None
        
        # Get rate limit settings dynamically (for test override support)
        max_calls = getattr(settings, 'RATE_LIMIT_MAX_CALLS', 2)
        time_window = getattr(settings, 'RATE_LIMIT_TIME_WINDOW', 1)  # seconds
        
        # Get endpoint identifier
        endpoint = self._get_endpoint_identifier(request)
        
        # Check rate limit
        if RateLimitTracker.is_rate_limited(
            user_id=user_id,
            endpoint=endpoint,
            max_calls=max_calls,
            time_window=time_window
        ):
            return JsonResponse(
                {'error': f'Call Limit Reached: {max_calls} calls per {time_window} seconds'}, 
                status=429
            )
        
        # Record this call
        RateLimitTracker.record_call(user_id=user_id, endpoint=endpoint)
        
        return None
    
    def _get_endpoint_identifier(self, request):
        """Generate endpoint identifier for rate limiting"""
        path = request.path
        method = request.method
        
        # Return the full path for rate limiting (as tests expect)
        return f"{method}:{path}" 