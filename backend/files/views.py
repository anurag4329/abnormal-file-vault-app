from django.shortcuts import render, get_object_or_404
from django.db.models import Q
from django.conf import settings
from django.utils.dateparse import parse_datetime, parse_date
from django.utils import timezone
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from .models import File, UserStorageStats, calculate_file_hash
from .serializers import FileSerializer, StorageStatsSerializer, FileTypesSerializer
import os
from datetime import datetime, time, timedelta

# Create your views here.

def parse_date_param(date_string):
    """Parse date parameter that can be in date or datetime format"""
    if not date_string:
        return None
    
    # Try parsing as datetime first (handles ISO format with time)
    parsed_datetime = parse_datetime(date_string)
    if parsed_datetime:
        return parsed_datetime
    
    # If that fails, try parsing as date only (YYYY-MM-DD)
    parsed_date = parse_date(date_string)
    if parsed_date:
        # Convert date to datetime at start of day in current timezone
        return timezone.make_aware(datetime.combine(parsed_date, time.min))
    
    return None

class FileViewSet(viewsets.ModelViewSet):
    queryset = File.objects.all()  # Base queryset for router registration
    serializer_class = FileSerializer
    
    def get_queryset(self):
        """Return files filtered by user_id from middleware"""
        user_id = getattr(self.request, 'user_id', None)
        if user_id:
            queryset = File.objects.filter(user_id=user_id)
            
            # Apply filters
            search = self.request.query_params.get('search', None)
            file_type = self.request.query_params.get('file_type', None)
            min_size = self.request.query_params.get('min_size', None)
            max_size = self.request.query_params.get('max_size', None)
            start_date = self.request.query_params.get('start_date', None)
            end_date = self.request.query_params.get('end_date', None)
            
            if search:
                queryset = queryset.filter(original_filename__icontains=search)
            
            if file_type:
                queryset = queryset.filter(file_type=file_type)
            
            if min_size:
                try:
                    queryset = queryset.filter(size__gte=int(min_size))
                except ValueError:
                    pass
            
            if max_size:
                try:
                    queryset = queryset.filter(size__lte=int(max_size))
                except ValueError:
                    pass
            
            if start_date:
                parsed_start_date = parse_date_param(start_date)
                if parsed_start_date:
                    queryset = queryset.filter(uploaded_at__gte=parsed_start_date)
            
            if end_date:
                parsed_end_date = parse_date_param(end_date)
                if parsed_end_date:
                    # For end_date, if it's just a date, we want to include the entire day
                    # So add 24 hours minus 1 microsecond to include everything until the end of that day
                    if parse_date(end_date) and not parse_datetime(end_date):
                        # It's a date only, so include the entire day
                        parsed_end_date = parsed_end_date.replace(hour=23, minute=59, second=59, microsecond=999999)
                    queryset = queryset.filter(uploaded_at__lte=parsed_end_date)
            
            return queryset
        return File.objects.none()

    def retrieve(self, request, *args, **kwargs):
        """Override retrieve to ensure user can only access their own files"""
        user_id = getattr(request, 'user_id', None)
        file_obj = get_object_or_404(File, id=kwargs['pk'])
        
        # Check if user owns this file
        if file_obj.user_id != user_id:
            return Response({'error': 'File not found'}, status=status.HTTP_404_NOT_FOUND)
        
        serializer = self.get_serializer(file_obj)
        return Response(serializer.data)

    def create(self, request, *args, **kwargs):
        user_id = getattr(request, 'user_id', None)
        if not user_id:
            return Response({'error': 'User ID not found'}, status=status.HTTP_400_BAD_REQUEST)
        
        file_obj = request.FILES.get('file')
        if not file_obj:
            return Response({'error': 'No file provided'}, status=status.HTTP_400_BAD_REQUEST)
        
        # Calculate file hash for deduplication
        file_hash = calculate_file_hash(file_obj)
        
        # Check storage quota
        storage_quota = getattr(settings, 'STORAGE_QUOTA_PER_USER', 10 * 1024 * 1024)
        user_stats, _ = UserStorageStats.objects.get_or_create(user_id=user_id)
        
        if user_stats.original_storage_used + file_obj.size > storage_quota:
            return Response(
                {'error': 'Storage quota exceeded'}, 
                status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE
            )
        
        # Check for global duplicates (same hash)
        existing_original = File.objects.filter(
            file_hash=file_hash, 
            is_reference=False
        ).first()
        
        if existing_original:
            # Create reference to existing file directly (even if user already has this file)
            # This allows multiple references per user and updates reference counts
            instance = File.objects.create(
                file=existing_original.file,  # Reference same physical file
                original_filename=file_obj.name,
                file_type=file_obj.content_type,
                size=file_obj.size,
                user_id=user_id,
                file_hash=file_hash,
                is_reference=True,
                original_file=existing_original
            )
            
            # Update user storage stats (add total but not original)
            user_stats.total_storage_used += file_obj.size
            user_stats.save()
            
            # Serialize the created instance for response
            serializer = self.get_serializer(instance)
            headers = self.get_success_headers(serializer.data)
            return Response(serializer.data, status=status.HTTP_201_CREATED, headers=headers)
        
        # No duplicate found, create new original file
        data = {
            'file': file_obj,
            'original_filename': file_obj.name,
            'file_type': file_obj.content_type,
            'size': file_obj.size,
            'user_id': user_id,
            'file_hash': file_hash,
            'is_reference': False
        }
        
        serializer = self.get_serializer(data=data)
        serializer.is_valid(raise_exception=True)
        instance = serializer.save()
        
        # Update the hash after file is saved (needed for file access)
        if instance.file_hash == 'default_hash':
            instance.file_hash = file_hash
            instance.save()
        
        # Update user storage stats
        user_stats.total_storage_used += file_obj.size
        user_stats.original_storage_used += file_obj.size
        user_stats.save()
        
        headers = self.get_success_headers(serializer.data)
        return Response(serializer.data, status=status.HTTP_201_CREATED, headers=headers)

    def destroy(self, request, *args, **kwargs):
        """Override destroy to handle reference counting"""
        user_id = getattr(request, 'user_id', None)
        file_obj = get_object_or_404(File, id=kwargs['pk'])
        
        # Check if user owns this file
        if file_obj.user_id != user_id:
            return Response({'error': 'File not found'}, status=status.HTTP_404_NOT_FOUND)
        
        file_size = file_obj.size
        is_reference = file_obj.is_reference
        
        # Delete the file
        file_obj.delete()
        
        # Update user storage stats
        user_stats = UserStorageStats.objects.get(user_id=user_id)
        user_stats.total_storage_used -= file_size
        if not is_reference:
            user_stats.original_storage_used -= file_size
        user_stats.save()
        
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=False, methods=['get'])
    def storage_stats(self, request):
        """Get storage statistics for the current user"""
        user_id = getattr(request, 'user_id', None)
        if not user_id:
            return Response({'error': 'User ID not found'}, status=status.HTTP_400_BAD_REQUEST)
        
        stats, _ = UserStorageStats.objects.get_or_create(user_id=user_id)
        
        # Auto-fix corrupted storage stats if detected
        if (stats.original_storage_used > stats.total_storage_used or 
            stats.original_storage_used < 0 or 
            stats.total_storage_used < 0):
            # Data is corrupted, recalculate from files
            stats.recalculate_from_files()
        
        serializer = StorageStatsSerializer(stats)
        return Response(serializer.data)

    @action(detail=False, methods=['get'])
    def file_types(self, request):
        """Get available file types for the current user"""
        user_id = getattr(request, 'user_id', None)
        if not user_id:
            return Response({'error': 'User ID not found'}, status=status.HTTP_400_BAD_REQUEST)
        
        file_types = File.objects.filter(user_id=user_id).values_list('file_type', flat=True)
        unique_file_types = sorted(list(set(file_types)))  # Ensure uniqueness and sort for consistent output
        serializer = FileTypesSerializer({'file_types': unique_file_types})
        return Response(serializer.data)

    @action(detail=False, methods=['post'])
    def recalculate_storage(self, request):
        """Recalculate storage statistics for the current user"""
        user_id = getattr(request, 'user_id', None)
        if not user_id:
            return Response({'error': 'User ID not found'}, status=status.HTTP_400_BAD_REQUEST)
        
        stats, _ = UserStorageStats.objects.get_or_create(user_id=user_id)
        
        # Capture before values
        before = {
            'total_storage_used': stats.total_storage_used,
            'original_storage_used': stats.original_storage_used
        }
        
        # Recalculate
        recalculated = stats.recalculate_from_files()
        
        return Response({
            'message': 'Storage stats recalculated',
            'before_recalculation': before,
            'after_recalculation': recalculated
        })
