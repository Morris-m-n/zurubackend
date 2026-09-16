from django.apps import AppConfig


# api/apps.py
import os
import firebase_admin
from firebase_admin import credentials
from django.apps import AppConfig
from django.conf import settings


class ApiConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'api'

    def ready(self):
        if not firebase_admin._apps:
            cred_path = getattr(settings, 'FIREBASE_SERVICE_ACCOUNT_PATH', None)
            
            if cred_path and os.path.exists(cred_path):
                cred = credentials.Certificate(cred_path)
                firebase_admin.initialize_app(cred)
                print("--> Firebase Admin SDK successfully initialized!")
            else:
                print(f"--> Warning: Firebase key not found at {cred_path}")