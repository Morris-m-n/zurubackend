from django.urls import path
from . import views

app_name = 'admin_portal'

urlpatterns = [
    path('login/', views.admin_login_view, name='login'),
    path('logout/', views.admin_logout_view, name='logout'),
    path('', views.kyc_list_view, name='kyc_list'),
    path('verify/<uuid:provider_id>/', views.kyc_detail_view, name='kyc_detail'),
    path('verify/<uuid:provider_id>/approve/', views.approve_kyc_view, name='approve_kyc'),
    path('verify/<uuid:provider_id>/reject/', views.reject_kyc_view, name='reject_kyc'),
    path('document/<uuid:doc_id>/review/', views.review_document_view, name='review_document'),
    path("services/", views.services_list, name="services_list"),
    path("services/<str:service_type>/<uuid:pk>/", views.service_detail, name="service_detail"),
    path("services/<str:service_type>/<uuid:pk>/approve/", views.approve_service, name="approve_service"),

    path(
        'verifications/', 
        views.user_verification_list_view, 
        name='user_verification_list'
    ),
    path(
        'verifications/<int:verification_id>/', 
        views.user_verification_detail_view, 
        name='user_verification_detail'
    ),
    path(
        'verifications/<int:verification_id>/review/', 
        views.review_user_verification_view, 
        name='review_user_verification'
    ),
]