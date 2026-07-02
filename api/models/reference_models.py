from django.db import models


class ReferenceCategory(models.Model):
    code = models.CharField(max_length=100, unique=True)
    name = models.CharField(max_length=255)
    description = models.TextField(blank=True, null=True)
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "reference_categories"
        ordering = ["sort_order", "name"]

    def __str__(self):
        return self.name


class ReferenceItem(models.Model):
    category = models.ForeignKey(
        ReferenceCategory,
        on_delete=models.CASCADE,
        related_name="items",
    )
    code = models.CharField(max_length=100)
    label = models.CharField(max_length=255)
    description = models.TextField(blank=True, null=True)
    sort_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "reference_items"
        ordering = ["sort_order", "label"]
        unique_together = ("category", "code")

    def __str__(self):
        return f"{self.category.code}:{self.code}"
