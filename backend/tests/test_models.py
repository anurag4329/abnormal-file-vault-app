import os
import tempfile
from django.test import TestCase
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from datetime import timedelta
from files.models import File, UserStorageStats, RateLimitTracker, calculate_file_hash


class FileModelTest(TestCase):
    def setUp(self):
        """Set up test data for each test method."""
        self.test_user1 = "test_user_1"
        self.test_user2 = "test_user_2"
        
        # Create test file content
        self.test_content = b"This is test file content"
        self.test_file = SimpleUploadedFile(
            "test.txt", 
            self.test_content, 
            content_type="text/plain"
        )
        
        # Create another test file with different content
        self.test_content2 = b"This is different test content"
        self.test_file2 = SimpleUploadedFile(
            "test2.txt", 
            self.test_content2, 
            content_type="text/plain"
        )

    def test_file_creation(self):
        """Test basic file creation with all required fields."""
        file_obj = File.objects.create(
            file=self.test_file,
            original_filename="test.txt",
            file_type="text/plain",
            size=len(self.test_content),
            user_id=self.test_user1,
            file_hash="test_hash",
            is_reference=False
        )
        
        self.assertEqual(file_obj.original_filename, "test.txt")
        self.assertEqual(file_obj.user_id, self.test_user1)
        self.assertEqual(file_obj.file_hash, "test_hash")
        self.assertFalse(file_obj.is_reference)
        self.assertIsNone(file_obj.original_file)

    def test_file_hash_calculation(self):
        """Test file hash calculation function."""
        # Create a temporary file-like object
        test_file = SimpleUploadedFile("test.txt", self.test_content)
        
        # Calculate hash
        file_hash = calculate_file_hash(test_file)
        
        # Hash should be consistent
        test_file2 = SimpleUploadedFile("test.txt", self.test_content)
        file_hash2 = calculate_file_hash(test_file2)
        
        self.assertEqual(file_hash, file_hash2)
        self.assertEqual(len(file_hash), 64)  # SHA-256 produces 64-character hex string

    def test_reference_counting(self):
        """Test reference counting for original files."""
        # Create original file
        original_file = File.objects.create(
            file=self.test_file,
            original_filename="test.txt",
            file_type="text/plain",
            size=len(self.test_content),
            user_id=self.test_user1,
            file_hash="test_hash",
            is_reference=False
        )
        
        # Initially no references
        self.assertEqual(original_file.reference_count, 0)
        
        # Create references
        ref1 = File.objects.create(
            file=original_file.file,
            original_filename="test.txt",
            file_type="text/plain",
            size=len(self.test_content),
            user_id=self.test_user2,
            file_hash="test_hash",
            is_reference=True,
            original_file=original_file
        )
        
        ref2 = File.objects.create(
            file=original_file.file,
            original_filename="test.txt",
            file_type="text/plain",
            size=len(self.test_content),
            user_id=self.test_user1,
            file_hash="test_hash",
            is_reference=True,
            original_file=original_file
        )
        
        # Refresh from database
        original_file.refresh_from_db()
        
        # Should have 2 references
        self.assertEqual(original_file.reference_count, 2)
        
        # References should have 0 reference count
        self.assertEqual(ref1.reference_count, 0)
        self.assertEqual(ref2.reference_count, 0)

    def test_file_deletion_with_references(self):
        """Test that file deletion respects reference counting."""
        # Create original file
        original_file = File.objects.create(
            file=self.test_file,
            original_filename="test.txt",
            file_type="text/plain",
            size=len(self.test_content),
            user_id=self.test_user1,
            file_hash="test_hash",
            is_reference=False
        )
        
        # Create reference
        ref_file = File.objects.create(
            file=original_file.file,
            original_filename="test.txt",
            file_type="text/plain",
            size=len(self.test_content),
            user_id=self.test_user2,
            file_hash="test_hash",
            is_reference=True,
            original_file=original_file
        )
        
        # Store file path
        file_path = original_file.file.path
        
        # Delete reference first
        ref_file.delete()
        
        # Original file should still exist
        self.assertTrue(File.objects.filter(id=original_file.id).exists())
        
        # File should still exist on disk (original still has it)
        # Note: In tests, the file might not actually be written to disk
        # This would need integration testing for full file system validation

    def test_str_representation(self):
        """Test string representation of File model."""
        file_obj = File.objects.create(
            file=self.test_file,
            original_filename="test.txt",
            file_type="text/plain",
            size=len(self.test_content),
            user_id=self.test_user1,
            file_hash="test_hash",
            is_reference=False
        )
        
        self.assertEqual(str(file_obj), "test.txt")


class UserStorageStatsTest(TestCase):
    def setUp(self):
        """Set up test data."""
        self.test_user = "test_user"
        self.test_content = b"This is test file content"

    def test_storage_stats_creation(self):
        """Test UserStorageStats model creation."""
        stats = UserStorageStats.objects.create(
            user_id=self.test_user,
            total_storage_used=1000,
            original_storage_used=800
        )
        
        self.assertEqual(stats.user_id, self.test_user)
        self.assertEqual(stats.total_storage_used, 1000)
        self.assertEqual(stats.original_storage_used, 800)

    def test_storage_savings_calculation(self):
        """Test storage savings property calculation."""
        stats = UserStorageStats.objects.create(
            user_id=self.test_user,
            total_storage_used=1000,
            original_storage_used=800
        )
        
        # Storage savings = total - original
        self.assertEqual(stats.storage_savings, 200)

    def test_savings_percentage_calculation(self):
        """Test savings percentage calculation."""
        stats = UserStorageStats.objects.create(
            user_id=self.test_user,
            total_storage_used=1000,
            original_storage_used=800
        )
        
        # Savings percentage = (savings / total) * 100 = (200/1000) * 100 = 20%
        self.assertEqual(stats.savings_percentage, 20.0)

    def test_savings_percentage_with_zero_total(self):
        """Test savings percentage when total storage is zero."""
        stats = UserStorageStats.objects.create(
            user_id=self.test_user,
            total_storage_used=0,
            original_storage_used=0
        )
        
        self.assertEqual(stats.savings_percentage, 0)

    def test_recalculate_from_files(self):
        """Test recalculation of storage stats from actual files."""
        # Create UserStorageStats
        stats = UserStorageStats.objects.create(
            user_id=self.test_user,
            total_storage_used=0,
            original_storage_used=0
        )
        
        # Create files for the user
        file1 = File.objects.create(
            file=SimpleUploadedFile("test1.txt", self.test_content),
            original_filename="test1.txt",
            file_type="text/plain",
            size=100,
            user_id=self.test_user,
            file_hash="hash1",
            is_reference=False
        )
        
        file2 = File.objects.create(
            file=file1.file,
            original_filename="test2.txt",
            file_type="text/plain",
            size=100,
            user_id=self.test_user,
            file_hash="hash1",
            is_reference=True,
            original_file=file1
        )
        
        # Recalculate
        result = stats.recalculate_from_files()
        
        # Check calculations
        self.assertEqual(result['total_storage_used'], 200)  # Both files
        self.assertEqual(result['original_storage_used'], 100)  # Only original file
        self.assertEqual(result['storage_savings'], 100)  # Difference
        self.assertEqual(result['savings_percentage'], 50.0)  # 100/200 * 100

    def test_str_representation(self):
        """Test string representation of UserStorageStats."""
        stats = UserStorageStats.objects.create(
            user_id=self.test_user,
            total_storage_used=1000,
            original_storage_used=800
        )
        
        self.assertEqual(str(stats), f"Storage stats for {self.test_user}")


class RateLimitTrackerTest(TestCase):
    def setUp(self):
        """Set up test data."""
        self.test_user = "test_user"
        self.test_endpoint = "POST:/api/files/"

    def test_rate_limit_tracker_creation(self):
        """Test RateLimitTracker creation."""
        tracker = RateLimitTracker.objects.create(
            user_id=self.test_user,
            endpoint=self.test_endpoint
        )
        
        self.assertEqual(tracker.user_id, self.test_user)
        self.assertEqual(tracker.endpoint, self.test_endpoint)
        self.assertIsNotNone(tracker.timestamp)

    def test_is_rate_limited_within_limit(self):
        """Test rate limiting when within limits."""
        # Create one call
        RateLimitTracker.objects.create(
            user_id=self.test_user,
            endpoint=self.test_endpoint
        )
        
        # Check if rate limited (max 2 calls per second)
        is_limited = RateLimitTracker.is_rate_limited(
            user_id=self.test_user,
            endpoint=self.test_endpoint,
            max_calls=2,
            time_window=1
        )
        
        self.assertFalse(is_limited)

    def test_is_rate_limited_exceeds_limit(self):
        """Test rate limiting when exceeding limits."""
        # Create 2 calls within the time window
        RateLimitTracker.objects.create(
            user_id=self.test_user,
            endpoint=self.test_endpoint
        )
        RateLimitTracker.objects.create(
            user_id=self.test_user,
            endpoint=self.test_endpoint
        )
        
        # Check if rate limited (max 2 calls per second)
        is_limited = RateLimitTracker.is_rate_limited(
            user_id=self.test_user,
            endpoint=self.test_endpoint,
            max_calls=2,
            time_window=1
        )
        
        self.assertTrue(is_limited)

    def test_rate_limit_different_users(self):
        """Test that rate limiting is per-user."""
        # Create 2 calls for user1
        RateLimitTracker.objects.create(
            user_id=self.test_user,
            endpoint=self.test_endpoint
        )
        RateLimitTracker.objects.create(
            user_id=self.test_user,
            endpoint=self.test_endpoint
        )
        
        # User1 should be rate limited
        is_limited_user1 = RateLimitTracker.is_rate_limited(
            user_id=self.test_user,
            endpoint=self.test_endpoint,
            max_calls=2,
            time_window=1
        )
        
        # User2 should not be rate limited
        is_limited_user2 = RateLimitTracker.is_rate_limited(
            user_id="different_user",
            endpoint=self.test_endpoint,
            max_calls=2,
            time_window=1
        )
        
        self.assertTrue(is_limited_user1)
        self.assertFalse(is_limited_user2)

    def test_record_call(self):
        """Test recording API calls."""
        initial_count = RateLimitTracker.objects.filter(
            user_id=self.test_user,
            endpoint=self.test_endpoint
        ).count()
        
        RateLimitTracker.record_call(
            user_id=self.test_user,
            endpoint=self.test_endpoint
        )
        
        final_count = RateLimitTracker.objects.filter(
            user_id=self.test_user,
            endpoint=self.test_endpoint
        ).count()
        
        self.assertEqual(final_count, initial_count + 1)

    def test_old_records_cleanup(self):
        """Test that old records are cleaned up."""
        # Create an old record (2 hours ago)
        old_timestamp = timezone.now() - timedelta(hours=2)
        old_tracker = RateLimitTracker.objects.create(
            user_id=self.test_user,
            endpoint=self.test_endpoint
        )
        # Manually set old timestamp
        RateLimitTracker.objects.filter(id=old_tracker.id).update(timestamp=old_timestamp)
        
        # Record a new call (this should trigger cleanup)
        RateLimitTracker.record_call(
            user_id=self.test_user,
            endpoint=self.test_endpoint
        )
        
        # Old record should be cleaned up
        self.assertFalse(
            RateLimitTracker.objects.filter(timestamp__lt=timezone.now() - timedelta(hours=1)).exists()
        )

    def test_str_representation(self):
        """Test string representation of RateLimitTracker."""
        tracker = RateLimitTracker.objects.create(
            user_id=self.test_user,
            endpoint=self.test_endpoint
        )
        
        expected_str = f"{self.test_user} - {self.test_endpoint} at {tracker.timestamp}"
        self.assertEqual(str(tracker), expected_str) 