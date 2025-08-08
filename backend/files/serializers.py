from rest_framework import serializers
from .models import File, UserStorageStats

class RelativeFileField(serializers.FileField):
    """Custom file field that returns relative URL instead of absolute URL"""
    
    def to_representation(self, value):
        if value == '':
            return ''
        
        if not value:
            return None
        
        # Return just the relative URL path without domain
        return value.url

class FileSerializer(serializers.ModelSerializer):
    file = RelativeFileField()
    reference_count = serializers.ReadOnlyField()
    
    class Meta:
        model = File
        fields = [
            'id', 'file', 'original_filename', 'file_type', 'size', 
            'uploaded_at', 'user_id', 'file_hash', 'is_reference', 
            'original_file', 'reference_count'
        ]
        read_only_fields = [
            'id', 'uploaded_at', 'file_hash', 'is_reference', 
            'original_file', 'reference_count'
        ]

class StorageStatsSerializer(serializers.ModelSerializer):
    storage_savings = serializers.ReadOnlyField()
    savings_percentage = serializers.ReadOnlyField()
    
    class Meta:
        model = UserStorageStats
        fields = [
            'user_id', 'total_storage_used', 'original_storage_used',
            'storage_savings', 'savings_percentage'
        ]
        read_only_fields = [
            'user_id', 'total_storage_used', 'original_storage_used',
            'storage_savings', 'savings_percentage'
        ]

class FileTypesSerializer(serializers.Serializer):
    """Serializer for available file types endpoint"""
    file_types = serializers.ListField(child=serializers.CharField()) 