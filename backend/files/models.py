from django.db import models
from django.utils import timezone
from datetime import timedelta
import uuid
import os
import hashlib

def file_upload_path(instance, filename):
    """Generate file path for new file upload"""
    ext = filename.split('.')[-1]
    filename = f"{uuid.uuid4()}.{ext}"
    return os.path.join('uploads', filename)

def calculate_file_hash(file_obj):
    """Calculate SHA-256 hash of file content"""
    hash_sha256 = hashlib.sha256()
    for chunk in file_obj.chunks():
        hash_sha256.update(chunk)
    return hash_sha256.hexdigest()

class File(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    file = models.FileField(upload_to=file_upload_path)
    original_filename = models.CharField(max_length=255)
    file_type = models.CharField(max_length=100)
    size = models.BigIntegerField()
    uploaded_at = models.DateTimeField(auto_now_add=True)
    
    # Enhanced fields for deduplication and user management
    user_id = models.CharField(max_length=255, db_index=True, default="default_user")
    file_hash = models.CharField(max_length=64, db_index=True, default="default_hash")
    is_reference = models.BooleanField(default=False)
    original_file = models.ForeignKey('self', null=True, blank=True, on_delete=models.CASCADE, related_name='references')
    
    class Meta:
        ordering = ['-uploaded_at']
        indexes = [
            models.Index(fields=['user_id', '-uploaded_at']),
            models.Index(fields=['file_hash']),
            models.Index(fields=['user_id', 'file_type']),
        ]
    
    def __str__(self):
        return self.original_filename
    
    @property
    def reference_count(self):
        """Count how many references this file has"""
        if self.is_reference:
            return 0
        return self.references.count()
    
    def delete(self, *args, **kwargs):
        """Custom delete to handle file cleanup only when no references exist"""
        if not self.is_reference and self.reference_count == 0:
            # This is an original file with no references, safe to delete physical file
            if self.file and os.path.isfile(self.file.path):
                os.remove(self.file.path)
        super().delete(*args, **kwargs)

class UserStorageStats(models.Model):
    user_id = models.CharField(max_length=255, unique=True, db_index=True)
    total_storage_used = models.BigIntegerField(default=0)  # Including references
    original_storage_used = models.BigIntegerField(default=0)  # Only original files
    last_updated = models.DateTimeField(auto_now=True)
    
    class Meta:
        verbose_name = "User Storage Statistics"
        verbose_name_plural = "User Storage Statistics"
    
    @property
    def storage_savings(self):
        """Calculate storage savings due to deduplication"""
        return self.total_storage_used - self.original_storage_used
    
    @property
    def savings_percentage(self):
        """Calculate percentage of storage saved"""
        if self.total_storage_used == 0:
            return 0
        return round((self.storage_savings / self.total_storage_used) * 100, 2)
    
    def recalculate_from_files(self):
        """Recalculate storage stats from actual files in database"""
        user_files = File.objects.filter(user_id=self.user_id)
        
        # Calculate total storage used (all files)
        total = sum(file_obj.size for file_obj in user_files)
        
        # Calculate original storage used (only non-reference files)
        original = sum(file_obj.size for file_obj in user_files if not file_obj.is_reference)
        
        # Update the values
        self.total_storage_used = total
        self.original_storage_used = original
        self.save()
        
        return {
            'total_storage_used': total,
            'original_storage_used': original,
            'storage_savings': self.storage_savings,
            'savings_percentage': self.savings_percentage
        }
    
    def __str__(self):
        return f"Storage stats for {self.user_id}"

class RateLimitTracker(models.Model):
    user_id = models.CharField(max_length=255, db_index=True)
    endpoint = models.CharField(max_length=100)
    timestamp = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        indexes = [
            models.Index(fields=['user_id', 'timestamp']),
        ]
    
    @classmethod
    def is_rate_limited(cls, user_id, endpoint, max_calls=2, time_window=1):
        """Check if user has exceeded rate limit for endpoint"""
        cutoff_time = timezone.now() - timedelta(seconds=time_window)
        recent_calls = cls.objects.filter(
            user_id=user_id,
            endpoint=endpoint,
            timestamp__gte=cutoff_time
        ).count()
        return recent_calls >= max_calls
    
    @classmethod
    def record_call(cls, user_id, endpoint):
        """Record an API call for rate limiting"""
        cls.objects.create(user_id=user_id, endpoint=endpoint)
        
        # Clean up old records (older than 1 hour)
        cutoff_time = timezone.now() - timedelta(hours=1)
        cls.objects.filter(timestamp__lt=cutoff_time).delete()
    
    def __str__(self):
        return f"{self.user_id} - {self.endpoint} at {self.timestamp}"
