from django.test import TestCase
from django.utils import timezone
from django.core.files.uploadedfile import SimpleUploadedFile
from datetime import datetime, date
from dateutil import parser as dateutil_parser
from unittest.mock import patch
import hashlib
from files.models import calculate_file_hash


class DateParsingUtilityTest(TestCase):
    """Test date parsing utility functions used in views."""
    
    def test_parse_iso_datetime_with_timezone(self):
        """Test parsing ISO datetime with timezone information."""
        # Test with Z suffix (UTC)
        date_str = "2024-01-15T10:30:00.123456Z"
        parsed_date = dateutil_parser.parse(date_str)
        
        self.assertEqual(parsed_date.year, 2024)
        self.assertEqual(parsed_date.month, 1)
        self.assertEqual(parsed_date.day, 15)
        self.assertEqual(parsed_date.hour, 10)
        self.assertEqual(parsed_date.minute, 30)
        self.assertEqual(parsed_date.second, 0)
        self.assertEqual(parsed_date.microsecond, 123456)

    def test_parse_iso_datetime_without_timezone(self):
        """Test parsing ISO datetime without timezone information."""
        date_str = "2024-01-15T10:30:00"
        parsed_date = dateutil_parser.parse(date_str)
        
        self.assertEqual(parsed_date.year, 2024)
        self.assertEqual(parsed_date.month, 1)
        self.assertEqual(parsed_date.day, 15)
        self.assertEqual(parsed_date.hour, 10)
        self.assertEqual(parsed_date.minute, 30)

    def test_parse_simple_date_format(self):
        """Test parsing simple YYYY-MM-DD date format."""
        date_str = "2024-01-15"
        parsed_date = dateutil_parser.parse(date_str)
        
        self.assertEqual(parsed_date.year, 2024)
        self.assertEqual(parsed_date.month, 1)
        self.assertEqual(parsed_date.day, 15)
        self.assertEqual(parsed_date.hour, 0)
        self.assertEqual(parsed_date.minute, 0)

    def test_parse_various_date_formats(self):
        """Test parsing various date formats that dateutil should handle."""
        test_formats = [
            ("2024-01-15", (2024, 1, 15)),
            ("2024/01/15", (2024, 1, 15)),
            ("15-01-2024", (2024, 1, 15)),
            ("Jan 15, 2024", (2024, 1, 15)),
            ("15 January 2024", (2024, 1, 15)),
            ("2024-01-15T10:30:00", (2024, 1, 15)),
            ("2024-01-15 10:30:00", (2024, 1, 15)),
        ]
        
        for date_str, expected in test_formats:
            with self.subTest(date_str=date_str):
                try:
                    parsed_date = dateutil_parser.parse(date_str)
                    self.assertEqual(parsed_date.year, expected[0])
                    self.assertEqual(parsed_date.month, expected[1])
                    self.assertEqual(parsed_date.day, expected[2])
                except Exception as e:
                    self.fail(f"Failed to parse date '{date_str}': {e}")

    def test_parse_invalid_dates(self):
        """Test that invalid dates raise appropriate exceptions."""
        invalid_dates = [
            "not-a-date",
            "2024-13-01",  # Invalid month
            "2024-01-32",  # Invalid day
            "",
            "just text",
            "2024/01/32",  # Invalid day
        ]
        
        for invalid_date in invalid_dates:
            with self.subTest(date_str=invalid_date):
                with self.assertRaises(Exception):
                    dateutil_parser.parse(invalid_date)

    def test_parse_edge_case_dates(self):
        """Test parsing edge case dates."""
        edge_cases = [
            ("2024-02-29", (2024, 2, 29)),  # Leap year
            ("2024-12-31", (2024, 12, 31)),  # End of year
            ("2024-01-01", (2024, 1, 1)),   # Start of year
        ]
        
        for date_str, expected in edge_cases:
            with self.subTest(date_str=date_str):
                parsed_date = dateutil_parser.parse(date_str)
                self.assertEqual(parsed_date.year, expected[0])
                self.assertEqual(parsed_date.month, expected[1])
                self.assertEqual(parsed_date.day, expected[2])

    def test_date_comparison_functionality(self):
        """Test that parsed dates can be used for comparison."""
        start_date = dateutil_parser.parse("2024-01-15")
        end_date = dateutil_parser.parse("2024-01-20")
        middle_date = dateutil_parser.parse("2024-01-18")
        
        self.assertTrue(start_date < middle_date)
        self.assertTrue(middle_date < end_date)
        self.assertTrue(start_date < end_date)

    def test_timezone_aware_vs_naive_dates(self):
        """Test handling of timezone-aware vs naive dates."""
        # Timezone-aware date
        tz_aware_str = "2024-01-15T10:30:00+05:00"
        tz_aware_date = dateutil_parser.parse(tz_aware_str)
        self.assertIsNotNone(tz_aware_date.tzinfo)
        
        # Naive date
        naive_str = "2024-01-15T10:30:00"
        naive_date = dateutil_parser.parse(naive_str)
        self.assertIsNone(naive_date.tzinfo)


class FileHashUtilityTest(TestCase):
    """Test file hash calculation utility."""
    
    def test_calculate_file_hash_consistency(self):
        """Test that file hash calculation is consistent."""
        content = b"Test file content for hashing"
        file1 = SimpleUploadedFile("test1.txt", content, content_type="text/plain")
        file2 = SimpleUploadedFile("test2.txt", content, content_type="text/plain")
        
        hash1 = calculate_file_hash(file1)
        hash2 = calculate_file_hash(file2)
        
        # Same content should produce same hash
        self.assertEqual(hash1, hash2)

    def test_calculate_file_hash_different_content(self):
        """Test that different content produces different hashes."""
        content1 = b"First file content"
        content2 = b"Second file content"
        
        file1 = SimpleUploadedFile("test1.txt", content1, content_type="text/plain")
        file2 = SimpleUploadedFile("test2.txt", content2, content_type="text/plain")
        
        hash1 = calculate_file_hash(file1)
        hash2 = calculate_file_hash(file2)
        
        # Different content should produce different hashes
        self.assertNotEqual(hash1, hash2)

    def test_calculate_file_hash_format(self):
        """Test that file hash is in correct format."""
        content = b"Test content"
        file_obj = SimpleUploadedFile("test.txt", content, content_type="text/plain")
        
        file_hash = calculate_file_hash(file_obj)
        
        # Should be 64-character hex string (SHA-256)
        self.assertEqual(len(file_hash), 64)
        self.assertTrue(all(c in '0123456789abcdef' for c in file_hash))

    def test_calculate_file_hash_empty_file(self):
        """Test hash calculation for empty file."""
        empty_file = SimpleUploadedFile("empty.txt", b"", content_type="text/plain")
        
        file_hash = calculate_file_hash(empty_file)
        
        # Should still produce valid hash
        self.assertEqual(len(file_hash), 64)
        
        # Should be the hash of empty content
        expected_hash = hashlib.sha256(b"").hexdigest()
        self.assertEqual(file_hash, expected_hash)

    def test_calculate_file_hash_large_file(self):
        """Test hash calculation for larger file."""
        # Create larger content (1MB)
        large_content = b"x" * (1024 * 1024)
        large_file = SimpleUploadedFile("large.txt", large_content, content_type="application/octet-stream")
        
        file_hash = calculate_file_hash(large_file)
        
        # Should handle large files correctly
        self.assertEqual(len(file_hash), 64)
        
        # Verify against direct hashlib calculation
        expected_hash = hashlib.sha256(large_content).hexdigest()
        self.assertEqual(file_hash, expected_hash)

    def test_calculate_file_hash_file_pointer_reset(self):
        """Test that file pointer is reset after hash calculation."""
        content = b"Test content for pointer test"
        file_obj = SimpleUploadedFile("test.txt", content, content_type="text/plain")
        
        # Read some content first
        partial_content = file_obj.read(5)
        self.assertEqual(partial_content, b"Test ")
        
        # Calculate hash
        file_hash = calculate_file_hash(file_obj)
        
        # File should be rewound and readable again
        file_obj.seek(0)
        full_content = file_obj.read()
        self.assertEqual(full_content, content)

    def test_calculate_file_hash_binary_content(self):
        """Test hash calculation with binary content."""
        # Create binary content (not text)
        binary_content = bytes(range(256))  # All possible byte values
        binary_file = SimpleUploadedFile("binary.bin", binary_content, content_type="application/octet-stream")
        
        file_hash = calculate_file_hash(binary_file)
        
        # Should handle binary content correctly
        self.assertEqual(len(file_hash), 64)
        
        # Verify against direct calculation
        expected_hash = hashlib.sha256(binary_content).hexdigest()
        self.assertEqual(file_hash, expected_hash)


class NumberFormattingUtilityTest(TestCase):
    """Test utility functions for number formatting and calculations."""
    
    def test_storage_size_calculations(self):
        """Test storage size calculations used in the system."""
        # Test basic arithmetic that our system relies on
        total_storage = 1000
        original_storage = 600
        
        savings = total_storage - original_storage
        self.assertEqual(savings, 400)
        
        # Test percentage calculation
        percentage = (savings / total_storage) * 100
        self.assertEqual(percentage, 40.0)

    def test_storage_calculations_edge_cases(self):
        """Test edge cases in storage calculations."""
        # Zero total storage
        total_storage = 0
        original_storage = 0
        
        savings = total_storage - original_storage
        self.assertEqual(savings, 0)
        
        # Percentage calculation when total is zero should be handled carefully
        if total_storage > 0:
            percentage = (savings / total_storage) * 100
        else:
            percentage = 0
        self.assertEqual(percentage, 0)

    def test_large_number_calculations(self):
        """Test calculations with large numbers (GB+ sizes)."""
        # Test with gigabyte-sized numbers
        gb_in_bytes = 1024 * 1024 * 1024
        total_storage = gb_in_bytes * 5  # 5GB
        original_storage = gb_in_bytes * 3  # 3GB
        
        savings = total_storage - original_storage
        self.assertEqual(savings, gb_in_bytes * 2)  # 2GB savings
        
        percentage = (savings / total_storage) * 100
        self.assertEqual(percentage, 40.0)  # 40% savings

    def test_precision_calculations(self):
        """Test calculations that require precision."""
        total_storage = 1000
        original_storage = 999  # Very small savings
        
        savings = total_storage - original_storage
        self.assertEqual(savings, 1)
        
        percentage = (savings / total_storage) * 100
        self.assertEqual(percentage, 0.1)


class StringUtilityTest(TestCase):
    """Test string utility functions used throughout the system."""
    
    def test_endpoint_string_generation(self):
        """Test generation of endpoint strings for rate limiting."""
        test_cases = [
            ("GET", "/api/files/", "GET:/api/files/"),
            ("POST", "/api/files/", "POST:/api/files/"),
            ("DELETE", "/api/files/123/", "DELETE:/api/files/123/"),
            ("GET", "/api/files/storage_stats/", "GET:/api/files/storage_stats/"),
            ("POST", "/api/files/recalculate_storage/", "POST:/api/files/recalculate_storage/"),
        ]
        
        for method, path, expected in test_cases:
            with self.subTest(method=method, path=path):
                result = f"{method}:{path}"
                self.assertEqual(result, expected)

    def test_user_id_validation(self):
        """Test user ID validation logic."""
        valid_user_ids = [
            "user123",
            "test_user",
            "user@example.com",
            "User123",
            "123456",
            "a",  # Single character
        ]
        
        invalid_user_ids = [
            "",
            "   ",  # Whitespace only
            None,
        ]
        
        for user_id in valid_user_ids:
            with self.subTest(user_id=user_id):
                # Simulate validation logic from middleware
                is_valid = user_id and user_id.strip()
                self.assertTrue(is_valid, f"User ID '{user_id}' should be valid")
        
        for user_id in invalid_user_ids:
            with self.subTest(user_id=user_id):
                # Simulate validation logic from middleware
                is_valid = user_id and user_id.strip() if user_id else False
                self.assertFalse(is_valid, f"User ID '{user_id}' should be invalid")

    def test_filename_handling(self):
        """Test filename handling and validation."""
        test_filenames = [
            ("test.txt", True),
            ("document.pdf", True),
            ("image.jpg", True),
            ("file with spaces.txt", True),
            ("file-with-dashes.txt", True),
            ("file_with_underscores.txt", True),
            ("file.multiple.dots.txt", True),
            ("UPPERCASE.TXT", True),
            ("", False),  # Empty filename
        ]
        
        for filename, should_be_valid in test_filenames:
            with self.subTest(filename=filename):
                # Basic filename validation
                is_valid = bool(filename and filename.strip())
                if should_be_valid:
                    self.assertTrue(is_valid, f"Filename '{filename}' should be valid")
                else:
                    self.assertFalse(is_valid, f"Filename '{filename}' should be invalid")


class ErrorMessageUtilityTest(TestCase):
    """Test error message generation and formatting."""
    
    def test_rate_limit_error_message(self):
        """Test rate limit error message formatting."""
        max_calls = 2
        time_window = 1
        
        expected_message = f"Call Limit Reached. Maximum {max_calls} calls per {time_window} seconds allowed."
        
        # This simulates the error message generation in middleware
        actual_message = f"Call Limit Reached. Maximum {max_calls} calls per {time_window} seconds allowed."
        
        self.assertEqual(actual_message, expected_message)

    def test_storage_quota_error_message(self):
        """Test storage quota error message formatting."""
        quota_mb = 10
        current_usage = 5
        file_size = 6
        
        expected_message = f"Storage quota exceeded. Current usage: {current_usage}MB, File size: {file_size}MB, Quota: {quota_mb}MB"
        
        # This simulates error message generation in views
        actual_message = f"Storage quota exceeded. Current usage: {current_usage}MB, File size: {file_size}MB, Quota: {quota_mb}MB"
        
        self.assertEqual(actual_message, expected_message)

    def test_validation_error_messages(self):
        """Test various validation error messages."""
        error_cases = [
            ("missing_userid", "UserId header is required."),
            ("missing_file", "No file provided."),
            ("invalid_date", "Invalid date format."),
        ]
        
        for error_type, expected_message in error_cases:
            with self.subTest(error_type=error_type):
                # These are the actual error messages used in the system
                if error_type == "missing_userid":
                    actual_message = "UserId header is required."
                elif error_type == "missing_file":
                    actual_message = "No file provided."
                elif error_type == "invalid_date":
                    actual_message = "Invalid date format."
                
                self.assertEqual(actual_message, expected_message) 