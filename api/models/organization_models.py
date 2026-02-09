"""
Organization Models
Models related to organizations, departments, and teams
"""
from django.db import models


class Organizations(models.Model):
    """Organization/Company model"""
    
    organization_id = models.BigAutoField(primary_key=True)
    name = models.CharField(max_length=255)
    email = models.CharField(max_length=255, blank=True, null=True)
    phone = models.CharField(max_length=255, blank=True, null=True)
    address = models.CharField(max_length=255, blank=True, null=True)
    industry_type = models.CharField(max_length=255, blank=True, null=True)
    created_at = models.CharField(max_length=255)
    updated_at = models.CharField(max_length=255, blank=True, null=True)
    
    class Meta:
        db_table = 'organizations'


class OrganizationUsers(models.Model):
    """Many-to-many relationship between organizations and users"""
    
    organization = models.ForeignKey(Organizations, on_delete=models.CASCADE)
    user = models.ForeignKey('Users', on_delete=models.CASCADE)
    role_in_org = models.CharField(max_length=255, blank=True, null=True)
    
    class Meta:
        db_table = 'organization_users'
        unique_together = ('organization', 'user')


class Departments(models.Model):
    """Department within an organization"""
    
    department_id = models.BigAutoField(primary_key=True)
    organization = models.ForeignKey(Organizations, on_delete=models.CASCADE)
    department_name = models.CharField(max_length=255)
    description = models.CharField(max_length=255, blank=True, null=True)
    
    class Meta:
        db_table = 'departments'


class Teams(models.Model):
    """Team within a department"""
    
    team_id = models.BigAutoField(primary_key=True)
    department = models.ForeignKey(Departments, on_delete=models.CASCADE)
    team_name = models.CharField(max_length=255)
    description = models.CharField(max_length=255, blank=True, null=True)
    
    class Meta:
        db_table = 'teams'


class OrganizationModules(models.Model):
    """Enabled modules for an organization"""
    
    organization = models.ForeignKey(Organizations, on_delete=models.CASCADE)
    module = models.ForeignKey('Modules', on_delete=models.CASCADE)
    is_enabled = models.BooleanField(default=True)
    config_json = models.JSONField(blank=True, null=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        db_table = 'organization_modules'
        unique_together = ('organization', 'module')


class OrganizationConfigurations(models.Model):
    """Organization-specific configuration settings"""
    
    config_id = models.IntegerField(primary_key=True)
    organization = models.ForeignKey(Organizations, on_delete=models.CASCADE)
    key = models.CharField(max_length=255)
    value = models.TextField()
    description = models.TextField(blank=True, null=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        db_table = 'organization_configurations'
        unique_together = ('organization', 'key')


class OrganizationReports(models.Model):
    """Link between organizations and reports"""
    
    organization = models.ForeignKey(Organizations, on_delete=models.CASCADE)
    report = models.ForeignKey('Reports', on_delete=models.CASCADE)
    
    class Meta:
        db_table = 'organization_reports'
        unique_together = ('organization', 'report')