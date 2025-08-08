from django.test import TestCase
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIRequestFactory
from unittest.mock import Mock, patch
from files.models import File, UserStorageStats
from files.serializers import FileSerializer, StorageStatsSerializer, RelativeFileField


class RelativeFileFieldTest(TestCase):
    def setUp(self):
        """Set up test data."""
        self.field = RelativeFileField()
        self.test_content = b"Test file content"
        self.test_file = SimpleUploadedFile("test.txt", self.test_content, content_type="text/plain")

    def test_to_representation_with_file(self):
        """Test that RelativeFileField returns relative URL."""
        # Create a file instance
        file_obj = File.objects.create(
            file=self.test_file,
            original_filename="test.txt",
            file_type="text/plain",
            size=len(self.test_content),
            user_id="test_user",
            file_hash="test_hash",
            is_reference=False
        )
        
        # Test the field representation
        result = self.field.to_representation(file_obj.file)
        
        # Should return relative URL (without domain)
        self.assertTrue(result.startswith('/media/'))
        self.assertIn('uploads/', result)  # File should be in uploads directory
        self.assertIn('.txt', result)  # Should preserve extension
        self.assertNotIn('http://', result)
        self.assertNotIn('localhost', result)

    def test_to_representation_with_none(self):
        """Test that RelativeFileField handles None values."""
        result = self.field.to_representation(None)
        self.assertIsNone(result)

    def test_to_representation_with_empty_string(self):
        """Test that RelativeFileField handles empty strings."""
        result = self.field.to_representation('')
        self.assertEqual(result, '')


class FileSerializerTest(TestCase):
    def setUp(self):
        """Set up test data."""
        self.factory = APIRequestFactory()
        self.test_content = b"Test file content for serializer testing"
        self.test_file = SimpleUploadedFile(
            "test.txt", 
            self.test_content, 
            content_type="text/plain"
        )

    def test_file_serialization_original_file(self):
        """Test serialization of an original file (not a reference)."""
        file_obj = File.objects.create(
            file=self.test_file,
            original_filename="test.txt",
            file_type="text/plain",
            size=len(self.test_content),
            user_id="test_user",
            file_hash="abc123",
            is_reference=False
        )
        
        serializer = FileSerializer(file_obj)
        data = serializer.data
        
        # Check all required fields (UUID as string)
        self.assertEqual(data['id'], str(file_obj.id))
        self.assertEqual(data['original_filename'], 'test.txt')
        self.assertEqual(data['file_type'], 'text/plain')
        self.assertEqual(data['size'], len(self.test_content))
        self.assertEqual(data['user_id'], 'test_user')
        self.assertEqual(data['file_hash'], 'abc123')
        self.assertFalse(data['is_reference'])
        self.assertIsNone(data['original_file'])
        self.assertEqual(data['reference_count'], 0)
        
        # File URL should be relative
        self.assertTrue(data['file'].startswith('/media/'))
        self.assertNotIn('http://', data['file'])
        
        # Should have timestamp
        self.assertIn('uploaded_at', data)

    def test_file_serialization_reference_file(self):
        """Test serialization of a reference file."""
        # Create original file
        original_file = File.objects.create(
            file=self.test_file,
            original_filename="original.txt",
            file_type="text/plain",
            size=len(self.test_content),
            user_id="user1",
            file_hash="abc123",
            is_reference=False
        )
        
        # Create reference file
        ref_file = File.objects.create(
            file=original_file.file,
            original_filename="reference.txt",
            file_type="text/plain",
            size=len(self.test_content),
            user_id="user2",
            file_hash="abc123",
            is_reference=True,
            original_file=original_file
        )
        
        serializer = FileSerializer(ref_file)
        data = serializer.data
        
        # Check reference-specific fields
        self.assertTrue(data['is_reference'])
        self.assertEqual(data['original_file'], original_file.id)
        self.assertEqual(data['reference_count'], 0)  # References don't have reference counts
        
        # Check that it has its own metadata
        self.assertEqual(data['original_filename'], 'reference.txt')
        self.assertEqual(data['user_id'], 'user2')

    def test_file_serialization_with_references(self):
        """Test serialization of original file that has references."""
        # Create original file
        original_file = File.objects.create(
            file=self.test_file,
            original_filename="original.txt",
            file_type="text/plain",
            size=len(self.test_content),
            user_id="user1",
            file_hash="abc123",
            is_reference=False
        )
        
        # Create reference files
        for i in range(3):
            File.objects.create(
                file=original_file.file,
                original_filename=f"ref{i}.txt",
                file_type="text/plain",
                size=len(self.test_content),
                user_id=f"user{i+2}",
                file_hash="abc123",
                is_reference=True,
                original_file=original_file
            )
        
        serializer = FileSerializer(original_file)
        data = serializer.data
        
        # Should show correct reference count
        self.assertEqual(data['reference_count'], 3)
        self.assertFalse(data['is_reference'])
        self.assertIsNone(data['original_file'])

    def test_file_serialization_readonly_fields(self):
        """Test that read-only fields are properly handled."""
        file_obj = File.objects.create(
            file=self.test_file,
            original_filename="test.txt",
            file_type="text/plain",
            size=len(self.test_content),
            user_id="test_user",
            file_hash="abc123",
            is_reference=False
        )
        
        serializer = FileSerializer(file_obj)
        
        # These fields should be read-only
        readonly_fields = [
            'id', 'uploaded_at', 'file_hash', 'is_reference', 
            'original_file', 'reference_count'
        ]
        
        for field_name in readonly_fields:
            self.assertIn(field_name, serializer.fields)
            self.assertTrue(serializer.fields[field_name].read_only)

    def test_file_serialization_multiple_files(self):
        """Test serialization of multiple files (list serialization)."""
        files = []
        for i in range(3):
            test_file = SimpleUploadedFile(f"test{i}.txt", self.test_content, content_type="text/plain")
            file_obj = File.objects.create(
                file=test_file,
                original_filename=f"test{i}.txt",
                file_type="text/plain",
                size=len(self.test_content),
                user_id="test_user",
                file_hash=f"hash{i}",
                is_reference=False
            )
            files.append(file_obj)
        
        serializer = FileSerializer(files, many=True)
        data = serializer.data
        
        self.assertEqual(len(data), 3)
        for i, file_data in enumerate(data):
            self.assertEqual(file_data['original_filename'], f'test{i}.txt')
            self.assertEqual(file_data['file_hash'], f'hash{i}')


class StorageStatsSerializerTest(TestCase):
    def setUp(self):
        """Set up test data."""
        self.test_user = "test_user"

    def test_storage_stats_serialization(self):
        """Test serialization of storage statistics."""
        stats = UserStorageStats.objects.create(
            user_id=self.test_user,
            total_storage_used=1000,
            original_storage_used=600
        )
        
        serializer = StorageStatsSerializer(stats)
        data = serializer.data
        
        # Check all required fields
        self.assertEqual(data['user_id'], self.test_user)
        self.assertEqual(data['total_storage_used'], 1000)
        self.assertEqual(data['original_storage_used'], 600)
        self.assertEqual(data['storage_savings'], 400)  # 1000 - 600
        self.assertEqual(data['savings_percentage'], 40.0)  # (400/1000) * 100

    def test_storage_stats_serialization_zero_total(self):
        """Test serialization when total storage is zero."""
        stats = UserStorageStats.objects.create(
            user_id=self.test_user,
            total_storage_used=0,
            original_storage_used=0
        )
        
        serializer = StorageStatsSerializer(stats)
        data = serializer.data
        
        self.assertEqual(data['total_storage_used'], 0)
        self.assertEqual(data['original_storage_used'], 0)
        self.assertEqual(data['storage_savings'], 0)
        self.assertEqual(data['savings_percentage'], 0)

    def test_storage_stats_serialization_no_savings(self):
        """Test serialization when there are no savings (no deduplication)."""
        stats = UserStorageStats.objects.create(
            user_id=self.test_user,
            total_storage_used=500,
            original_storage_used=500  # Same as total
        )
        
        serializer = StorageStatsSerializer(stats)
        data = serializer.data
        
        self.assertEqual(data['storage_savings'], 0)
        self.assertEqual(data['savings_percentage'], 0)

    def test_storage_stats_serialization_readonly_fields(self):
        """Test that all fields are read-only."""
        stats = UserStorageStats.objects.create(
            user_id=self.test_user,
            total_storage_used=1000,
            original_storage_used=600
        )
        
        serializer = StorageStatsSerializer(stats)
        
        # All fields should be read-only for storage stats
        for field_name in serializer.fields:
            self.assertTrue(serializer.fields[field_name].read_only)

    def test_storage_stats_does_not_include_last_updated(self):
        """Test that last_updated field is not included in serialization."""
        stats = UserStorageStats.objects.create(
            user_id=self.test_user,
            total_storage_used=1000,
            original_storage_used=600
        )
        
        serializer = StorageStatsSerializer(stats)
        data = serializer.data
        
        # last_updated should not be in the response
        self.assertNotIn('last_updated', data)

    def test_storage_stats_high_precision_calculation(self):
        """Test serialization with high precision calculations."""
        stats = UserStorageStats.objects.create(
            user_id=self.test_user,
            total_storage_used=1000,
            original_storage_used=999  # Very small savings
        )
        
        serializer = StorageStatsSerializer(stats)
        data = serializer.data
        
        self.assertEqual(data['storage_savings'], 1)
        self.assertEqual(data['savings_percentage'], 0.1)  # (1/1000) * 100

    def test_storage_stats_large_numbers(self):
        """Test serialization with large storage numbers."""
        large_total = 1024 * 1024 * 1024  # 1GB in bytes
        large_original = int(large_total * 0.7)  # 70% original
        
        stats = UserStorageStats.objects.create(
            user_id=self.test_user,
            total_storage_used=large_total,
            original_storage_used=large_original
        )
        
        serializer = StorageStatsSerializer(stats)
        data = serializer.data
        
        self.assertEqual(data['total_storage_used'], large_total)
        self.assertEqual(data['original_storage_used'], large_original)
        self.assertEqual(data['storage_savings'], large_total - large_original)
        
        # Should handle percentage calculation correctly
        expected_percentage = ((large_total - large_original) / large_total) * 100
        self.assertAlmostEqual(data['savings_percentage'], expected_percentage, places=2)


class SerializerIntegrationTest(TestCase):
    """Integration tests for serializers working together."""
    
    def setUp(self):
        """Set up test data."""
        self.test_content = b"Integration test content"
        self.test_file = SimpleUploadedFile("integration.txt", self.test_content, content_type="text/plain")

    def test_file_and_storage_stats_consistency(self):
        """Test that file serialization is consistent with storage stats."""
        user_id = "integration_user"
        
        # Create files
        file1 = File.objects.create(
            file=self.test_file,
            original_filename="file1.txt",
            file_type="text/plain",
            size=100,
            user_id=user_id,
            file_hash="hash1",
            is_reference=False
        )
        
        file2 = File.objects.create(
            file=file1.file,
            original_filename="file2.txt",
            file_type="text/plain",
            size=100,
            user_id=user_id,
            file_hash="hash1",
            is_reference=True,
            original_file=file1
        )
        
        # Create storage stats
        stats = UserStorageStats.objects.create(
            user_id=user_id,
            total_storage_used=200,  # Both files
            original_storage_used=100  # Only original
        )
        
        # Serialize data
        file_serializer = FileSerializer([file1, file2], many=True)
        stats_serializer = StorageStatsSerializer(stats)
        
        file_data = file_serializer.data
        stats_data = stats_serializer.data
        
        # Verify consistency
        self.assertEqual(len(file_data), 2)
        self.assertEqual(stats_data['user_id'], user_id)
        self.assertEqual(stats_data['total_storage_used'], 200)
        self.assertEqual(stats_data['original_storage_used'], 100)
        self.assertEqual(stats_data['storage_savings'], 100)
        self.assertEqual(stats_data['savings_percentage'], 50.0)
        
        # Verify file relationships
        original_file_data = next(f for f in file_data if not f['is_reference'])
        reference_file_data = next(f for f in file_data if f['is_reference'])
        
        self.assertEqual(original_file_data['reference_count'], 1)
        self.assertEqual(reference_file_data['original_file'], file1.id)

    def test_serializer_field_types(self):
        """Test that serializers return correct data types."""
        file_obj = File.objects.create(
            file=self.test_file,
            original_filename="type_test.txt",
            file_type="text/plain",
            size=100,
            user_id="type_user",
            file_hash="type_hash",
            is_reference=False
        )
        
        stats = UserStorageStats.objects.create(
            user_id="type_user",
            total_storage_used=500,
            original_storage_used=300
        )
        
        file_serializer = FileSerializer(file_obj)
        stats_serializer = StorageStatsSerializer(stats)
        
        file_data = file_serializer.data
        stats_data = stats_serializer.data
        
        # Check file data types
        self.assertIsInstance(file_data['id'], str)  # UUID serialized as string
        self.assertIsInstance(file_data['original_filename'], str)
        self.assertIsInstance(file_data['file_type'], str)
        self.assertIsInstance(file_data['size'], int)
        self.assertIsInstance(file_data['user_id'], str)
        self.assertIsInstance(file_data['file_hash'], str)
        self.assertIsInstance(file_data['is_reference'], bool)
        self.assertIsInstance(file_data['reference_count'], int)
        self.assertIsInstance(file_data['file'], str)
        
        # Check stats data types
        self.assertIsInstance(stats_data['user_id'], str)
        self.assertIsInstance(stats_data['total_storage_used'], int)
        self.assertIsInstance(stats_data['original_storage_used'], int)
        self.assertIsInstance(stats_data['storage_savings'], int)
        self.assertIsInstance(stats_data['savings_percentage'], float) 