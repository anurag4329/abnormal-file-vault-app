import json
from django.test import TestCase, override_settings
from django.urls import reverse
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from datetime import timedelta
from rest_framework.test import APITestCase, APIClient
from rest_framework import status
from unittest.mock import patch
from files.models import File, UserStorageStats, RateLimitTracker, calculate_file_hash


class FileViewSetTest(APITestCase):
    def setUp(self):
        """Set up test data for each test method."""
        self.client = APIClient()
        self.test_user1 = "test_user_1"
        self.test_user2 = "test_user_2"
        
        # Create test file content
        self.test_content = b"This is test file content for testing"
        self.test_file = SimpleUploadedFile(
            "test.txt", 
            self.test_content, 
            content_type="text/plain"
        )
        
        # Different content for deduplication testing
        self.test_content2 = b"This is different test content"
        self.test_file2 = SimpleUploadedFile(
            "test2.txt", 
            self.test_content2, 
            content_type="application/octet-stream"
        )
        
        # Create base URL
        self.files_url = '/api/files/'

    def test_missing_userid_header(self):
        """Test that requests without UserId header return 400."""
        response = self.client.get(self.files_url)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('UserId header is required', response.json()['error'])

    def test_file_upload_success(self):
        """Test successful file upload."""
        response = self.client.post(
            self.files_url,
            {'file': self.test_file},
            HTTP_USERID=self.test_user1
        )
        
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        
        data = response.json()
        self.assertEqual(data['original_filename'], 'test.txt')
        self.assertEqual(data['file_type'], 'text/plain')
        self.assertEqual(data['user_id'], self.test_user1)
        self.assertFalse(data['is_reference'])
        self.assertIsNone(data['original_file'])
        self.assertEqual(data['reference_count'], 0)

    def test_file_upload_no_file(self):
        """Test file upload without providing a file."""
        response = self.client.post(
            self.files_url,
            {},
            HTTP_USERID=self.test_user1
        )
        
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('No file provided', response.json()['error'])

    @override_settings(STORAGE_QUOTA_PER_USER=100)  # 100 bytes quota
    def test_storage_quota_exceeded(self):
        """Test storage quota enforcement."""
        # Create a file that exceeds quota
        large_content = b"x" * 150  # 150 bytes
        large_file = SimpleUploadedFile("large.txt", large_content, content_type="text/plain")
        
        response = self.client.post(
            self.files_url,
            {'file': large_file},
            HTTP_USERID=self.test_user1
        )
        
        self.assertEqual(response.status_code, status.HTTP_413_REQUEST_ENTITY_TOO_LARGE)
        self.assertIn('Storage quota exceeded', response.json()['error'])

    def test_file_deduplication_different_users(self):
        """Test file deduplication between different users."""
        # User 1 uploads file
        response1 = self.client.post(
            self.files_url,
            {'file': self.test_file},
            HTTP_USERID=self.test_user1
        )
        self.assertEqual(response1.status_code, status.HTTP_201_CREATED)
        original_file_id = response1.json()['id']
        
        # Reset file pointer for reuse
        self.test_file.seek(0)
        
        # User 2 uploads same file content
        test_file_copy = SimpleUploadedFile(
            "test_copy.txt", 
            self.test_content, 
            content_type="text/plain"
        )
        
        response2 = self.client.post(
            self.files_url,
            {'file': test_file_copy},
            HTTP_USERID=self.test_user2
        )
        
        self.assertEqual(response2.status_code, status.HTTP_201_CREATED)
        
        data2 = response2.json()
        self.assertTrue(data2['is_reference'])
        self.assertIsNotNone(data2['original_file'])
        
        # Check that reference count is updated
        original_file = File.objects.get(id=original_file_id)
        self.assertEqual(original_file.reference_count, 1)

    def test_file_deduplication_same_user(self):
        """Test file deduplication for same user (multiple references allowed)."""
        # User 1 uploads file
        response1 = self.client.post(
            self.files_url,
            {'file': self.test_file},
            HTTP_USERID=self.test_user1
        )
        self.assertEqual(response1.status_code, status.HTTP_201_CREATED)
        
        # Reset file for reuse
        self.test_file.seek(0)
        
        # Same user uploads same file again
        test_file_copy = SimpleUploadedFile(
            "test_copy.txt", 
            self.test_content, 
            content_type="text/plain"
        )
        
        response2 = self.client.post(
            self.files_url,
            {'file': test_file_copy},
            HTTP_USERID=self.test_user1
        )
        
        self.assertEqual(response2.status_code, status.HTTP_201_CREATED)
        data2 = response2.json()
        self.assertTrue(data2['is_reference'])

    def test_file_list_user_isolation(self):
        """Test that users only see their own files."""
        # User 1 uploads file
        self.client.post(
            self.files_url,
            {'file': self.test_file},
            HTTP_USERID=self.test_user1
        )
        
        # User 2 uploads different file
        self.client.post(
            self.files_url,
            {'file': self.test_file2},
            HTTP_USERID=self.test_user2
        )
        
        # User 1 should only see their file
        response1 = self.client.get(self.files_url, HTTP_USERID=self.test_user1)
        self.assertEqual(response1.status_code, status.HTTP_200_OK)
        data1 = response1.json()
        self.assertEqual(data1['count'], 1)
        self.assertEqual(data1['results'][0]['user_id'], self.test_user1)
        
        # User 2 should only see their file
        response2 = self.client.get(self.files_url, HTTP_USERID=self.test_user2)
        self.assertEqual(response2.status_code, status.HTTP_200_OK)
        data2 = response2.json()
        self.assertEqual(data2['count'], 1)
        self.assertEqual(data2['results'][0]['user_id'], self.test_user2)

    def test_file_filtering_by_search(self):
        """Test file filtering by filename search."""
        # Upload files with different names
        file1 = SimpleUploadedFile("document.txt", b"content1", content_type="text/plain")
        file2 = SimpleUploadedFile("image.jpg", b"content2", content_type="image/jpeg")
        
        self.client.post(self.files_url, {'file': file1}, HTTP_USERID=self.test_user1)
        self.client.post(self.files_url, {'file': file2}, HTTP_USERID=self.test_user1)
        
        # Search for "doc"
        response = self.client.get(
            self.files_url + '?search=doc',
            HTTP_USERID=self.test_user1
        )
        
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()
        self.assertEqual(data['count'], 1)
        self.assertIn('document', data['results'][0]['original_filename'])

    def test_file_filtering_by_type(self):
        """Test file filtering by file type."""
        # Upload files with different types
        file1 = SimpleUploadedFile("doc.txt", b"content1", content_type="text/plain")
        file2 = SimpleUploadedFile("img.jpg", b"content2", content_type="image/jpeg")
        
        self.client.post(self.files_url, {'file': file1}, HTTP_USERID=self.test_user1)
        self.client.post(self.files_url, {'file': file2}, HTTP_USERID=self.test_user1)
        
        # Filter by text/plain
        response = self.client.get(
            self.files_url + '?file_type=text/plain',
            HTTP_USERID=self.test_user1
        )
        
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()
        self.assertEqual(data['count'], 1)
        self.assertEqual(data['results'][0]['file_type'], 'text/plain')

    def test_file_filtering_by_size_range(self):
        """Test file filtering by size range."""
        # Upload files with different sizes
        small_file = SimpleUploadedFile("small.txt", b"x" * 10, content_type="text/plain")
        large_file = SimpleUploadedFile("large.txt", b"x" * 100, content_type="text/plain")
        
        self.client.post(self.files_url, {'file': small_file}, HTTP_USERID=self.test_user1)
        self.client.post(self.files_url, {'file': large_file}, HTTP_USERID=self.test_user1)
        
        # Filter by minimum size
        response = self.client.get(
            self.files_url + '?min_size=50',
            HTTP_USERID=self.test_user1
        )
        
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()
        self.assertEqual(data['count'], 1)
        self.assertEqual(data['results'][0]['size'], 100)

    def test_file_filtering_by_date_range(self):
        """Test file filtering by date range."""
        # Upload a file
        self.client.post(self.files_url, {'file': self.test_file}, HTTP_USERID=self.test_user1)
        
        # Test with today's date (use timezone-aware datetime)
        today = timezone.now().date().isoformat()
        response = self.client.get(
            self.files_url + f'?start_date={today}',
            HTTP_USERID=self.test_user1
        )
        
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()
        self.assertEqual(data['count'], 1)

    def test_file_filtering_invalid_parameters(self):
        """Test that invalid filter parameters are handled gracefully."""
        response = self.client.get(
            self.files_url + '?min_size=invalid&max_size=also_invalid',
            HTTP_USERID=self.test_user1
        )
        
        # Should still return 200 but ignore invalid parameters
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_file_retrieve_user_isolation(self):
        """Test that users can only retrieve their own files."""
        # User 1 uploads file
        response = self.client.post(
            self.files_url,
            {'file': self.test_file},
            HTTP_USERID=self.test_user1
        )
        file_id = response.json()['id']
        
        # User 1 can retrieve their file
        response1 = self.client.get(
            f'{self.files_url}{file_id}/',
            HTTP_USERID=self.test_user1
        )
        self.assertEqual(response1.status_code, status.HTTP_200_OK)
        
        # User 2 cannot retrieve user 1's file
        response2 = self.client.get(
            f'{self.files_url}{file_id}/',
            HTTP_USERID=self.test_user2
        )
        self.assertEqual(response2.status_code, status.HTTP_404_NOT_FOUND)

    def test_file_delete_user_isolation(self):
        """Test that users can only delete their own files."""
        # User 1 uploads file
        response = self.client.post(
            self.files_url,
            {'file': self.test_file},
            HTTP_USERID=self.test_user1
        )
        file_id = response.json()['id']
        
        # User 2 cannot delete user 1's file
        response2 = self.client.delete(
            f'{self.files_url}{file_id}/',
            HTTP_USERID=self.test_user2
        )
        self.assertEqual(response2.status_code, status.HTTP_404_NOT_FOUND)
        
        # User 1 can delete their file
        response1 = self.client.delete(
            f'{self.files_url}{file_id}/',
            HTTP_USERID=self.test_user1
        )
        self.assertEqual(response1.status_code, status.HTTP_204_NO_CONTENT)

    def test_storage_stats_endpoint(self):
        """Test storage statistics endpoint."""
        # Upload files to generate stats
        self.client.post(self.files_url, {'file': self.test_file}, HTTP_USERID=self.test_user1)
        
        # Get storage stats
        response = self.client.get(
            f'{self.files_url}storage_stats/',
            HTTP_USERID=self.test_user1
        )
        
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()
        
        # Check required fields
        self.assertIn('user_id', data)
        self.assertIn('total_storage_used', data)
        self.assertIn('original_storage_used', data)
        self.assertIn('storage_savings', data)
        self.assertIn('savings_percentage', data)
        
        self.assertEqual(data['user_id'], self.test_user1)

    def test_file_types_endpoint(self):
        """Test file types endpoint."""
        # Upload files with different types
        file1 = SimpleUploadedFile("doc.txt", b"content1", content_type="text/plain")
        file2 = SimpleUploadedFile("img.jpg", b"content2", content_type="image/jpeg")
        file3 = SimpleUploadedFile("doc2.txt", b"content3", content_type="text/plain")  # Duplicate type
        
        self.client.post(self.files_url, {'file': file1}, HTTP_USERID=self.test_user1)
        self.client.post(self.files_url, {'file': file2}, HTTP_USERID=self.test_user1)
        self.client.post(self.files_url, {'file': file3}, HTTP_USERID=self.test_user1)
        
        # Get file types
        response = self.client.get(
            f'{self.files_url}file_types/',
            HTTP_USERID=self.test_user1
        )
        
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()
        
        # Should return unique, sorted file types
        self.assertIn('file_types', data)
        file_types = data['file_types']
        self.assertIn('text/plain', file_types)
        self.assertIn('image/jpeg', file_types)
        
        # Should be unique (no duplicates)
        self.assertEqual(len(file_types), len(set(file_types)))
        
        # Should be sorted
        self.assertEqual(file_types, sorted(file_types))

    def test_recalculate_storage_endpoint(self):
        """Test storage recalculation endpoint."""
        # Upload files to generate stats
        self.client.post(self.files_url, {'file': self.test_file}, HTTP_USERID=self.test_user1)
        
        # Recalculate storage
        response = self.client.post(
            f'{self.files_url}recalculate_storage/',
            HTTP_USERID=self.test_user1
        )
        
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()
        
        self.assertIn('message', data)
        self.assertIn('before_recalculation', data)
        self.assertIn('after_recalculation', data)

    @override_settings(RATE_LIMIT_MAX_CALLS=100, RATE_LIMIT_TIME_WINDOW=1)
    def test_pagination(self):
        """Test pagination of file list."""
        # Upload multiple files
        for i in range(25):  # More than page size (20)
            file_content = f"content{i}".encode()
            test_file = SimpleUploadedFile(f"test{i}.txt", file_content, content_type="text/plain")
            self.client.post(self.files_url, {'file': test_file}, HTTP_USERID=self.test_user1)
        
        # Get first page
        response = self.client.get(self.files_url, HTTP_USERID=self.test_user1)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        
        data = response.json()
        self.assertEqual(data['count'], 25)  # Total files created
        self.assertEqual(len(data['results']), 20)  # Page size (first page)
        self.assertIsNotNone(data['next'])  # Should have next page
        self.assertIsNone(data['previous'])  # First page has no previous


class DateParsingTest(APITestCase):
    """Test the date parsing utility function."""
    
    def setUp(self):
        self.client = APIClient()
        self.test_user = "test_user"
        
        # Upload a test file
        test_file = SimpleUploadedFile("test.txt", b"content", content_type="text/plain")
        self.client.post(
            '/api/files/',
            {'file': test_file},
            HTTP_USERID=self.test_user
        )

    def test_date_filtering_iso_datetime(self):
        """Test date filtering with ISO datetime format."""
        today = timezone.now().isoformat()
        response = self.client.get(
            f'/api/files/?start_date={today}',
            HTTP_USERID=self.test_user
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_date_filtering_simple_date(self):
        """Test date filtering with simple date format (YYYY-MM-DD)."""
        today = timezone.now().date().isoformat()
        response = self.client.get(
            f'/api/files/?start_date={today}',
            HTTP_USERID=self.test_user
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_date_filtering_invalid_date(self):
        """Test date filtering with invalid date format."""
        response = self.client.get(
            '/api/files/?start_date=invalid-date',
            HTTP_USERID=self.test_user
        )
        # Should ignore invalid date and return all files
        self.assertEqual(response.status_code, status.HTTP_200_OK)


class RateLimitingTest(APITestCase):
    """Test rate limiting functionality."""
    
    def setUp(self):
        self.client = APIClient()
        self.test_user = "rate_limit_user"
        self.files_url = '/api/files/'

    @override_settings(RATE_LIMIT_MAX_CALLS=2, RATE_LIMIT_TIME_WINDOW=1)
    def test_rate_limiting_enforcement(self):
        """Test that rate limiting is enforced."""
        test_file = SimpleUploadedFile("test.txt", b"content", content_type="text/plain")
        
        # Make 2 calls (within limit)
        response1 = self.client.get(self.files_url, HTTP_USERID=self.test_user)
        self.assertEqual(response1.status_code, status.HTTP_200_OK)
        
        response2 = self.client.get(self.files_url, HTTP_USERID=self.test_user)
        self.assertEqual(response2.status_code, status.HTTP_200_OK)
        
        # Third call should be rate limited
        response3 = self.client.get(self.files_url, HTTP_USERID=self.test_user)
        self.assertEqual(response3.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertIn('Call Limit Reached', response3.json()['error'])

    @override_settings(RATE_LIMIT_MAX_CALLS=2, RATE_LIMIT_TIME_WINDOW=1)
    def test_rate_limiting_per_user(self):
        """Test that rate limiting is applied per user."""
        # User 1 makes 2 calls
        response1 = self.client.get(self.files_url, HTTP_USERID=self.test_user)
        response2 = self.client.get(self.files_url, HTTP_USERID=self.test_user)
        
        # User 1's third call should be rate limited
        response3 = self.client.get(self.files_url, HTTP_USERID=self.test_user)
        self.assertEqual(response3.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        
        # User 2 should still be able to make calls
        response4 = self.client.get(self.files_url, HTTP_USERID="different_user")
        self.assertEqual(response4.status_code, status.HTTP_200_OK) 