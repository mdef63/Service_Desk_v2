from rest_framework import serializers

from .models import Attachment, Category, KnowledgeArticle, Ticket, UpdatedTicket


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ['id', 'name', 'description']


class AttachmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Attachment
        fields = ['id', 'file', 'uploaded_by', 'uploaded']
        read_only_fields = fields


class ArticleSerializer(serializers.ModelSerializer):
    category = CategorySerializer(read_only=True)

    class Meta:
        model = KnowledgeArticle
        fields = ['id', 'slug', 'title', 'summary', 'content', 'keywords',
                  'category', 'views', 'useful_count', 'created', 'modified']
        read_only_fields = fields


class CommentSerializer(serializers.ModelSerializer):
    author = serializers.StringRelatedField()

    class Meta:
        model = UpdatedTicket
        fields = ['id', 'ticket', 'date', 'Resolve', 'author']
        read_only_fields = ['date']


class TicketSerializer(serializers.ModelSerializer):
    created_by = serializers.StringRelatedField()
    assigned_to = serializers.StringRelatedField()
    category = CategorySerializer(read_only=True)
    priority_display = serializers.CharField(source='get_priority_display',
                                             read_only=True)
    status_display = serializers.CharField(source='get_status_display',
                                           read_only=True)
    attachments = AttachmentSerializer(many=True, read_only=True)
    comments = CommentSerializer(many=True, read_only=True)
    deadline = serializers.DateTimeField(read_only=True)
    is_overdue = serializers.BooleanField(read_only=True)

    class Meta:
        model = Ticket
        fields = [
            'id', 'slug', 'title', 'description', 'resolution',
            'priority', 'priority_display', 'status', 'status_display',
            'email_address', 'created', 'modified',
            'created_by', 'assigned_to', 'category',
            'attachments', 'comments', 'deadline', 'is_overdue',
        ]
        read_only_fields = ['slug', 'created', 'modified']
