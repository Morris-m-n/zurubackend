import logging
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import authenticate, login, logout
from django.contrib.admin.views.decorators import staff_member_required  # Fixed import
from django.contrib import messages
from django.db import transaction

from users.models import ProviderProfile, ProviderKYC, ProviderStatus, KYCDocument

logger = logging.getLogger(__name__)

def admin_login_view(request):
    """Staff session login view."""
    if request.user.is_authenticated and request.user.is_staff:
        return redirect('admin_portal:kyc_list')

    if request.method == 'POST':
        username = request.POST.get('username')
        password = request.POST.get('password')
        user = authenticate(request, username=username, password=password)

        if user is not None and user.is_staff:
            login(request, user)
            return redirect('admin_portal:kyc_list')
        else:
            messages.error(request, "Invalid credentials or insufficient staff permissions.")

    return render(request, 'admin_portal/login.html')


@staff_member_required(login_url='admin_portal:login')
def admin_logout_view(request):
    """Logs out staff member and redirects to login."""
    logout(request)
    return redirect('admin_portal:login')


@staff_member_required(login_url='admin_portal:login')
def kyc_list_view(request):
    """Dashboard listing providers by review status."""
    status_filter = request.GET.get('status', ProviderStatus.PENDING_REVIEW)
    
    # In kyc_list_view:
    providers = ProviderProfile.objects.filter(
        status=status_filter
    ).select_related('user_profile__user', 'kyc_data').order_by('-updated_at')

    context = {
        'providers': providers,
        'current_status': status_filter,
        'status_choices': ProviderStatus.choices,
        'pending_count': ProviderProfile.objects.filter(status=ProviderStatus.PENDING_REVIEW).count(),
    }
    return render(request, 'admin_portal/kyc_list.html', context)


@staff_member_required(login_url='admin_portal:login')
def kyc_detail_view(request, provider_id):
    """Side-by-side verification interface for a specific provider."""
    # In kyc_detail_view:
    provider = get_object_or_404(
        ProviderProfile.objects.select_related('user_profile__user', 'kyc_data'), 
        id=provider_id
    )
    
    kyc = getattr(provider, 'kyc_data', None)
    documents = kyc.documents.all() if kyc else []
    payout_method = provider.payout_methods.filter(is_primary=True).first()

    context = {
        'provider': provider,
        'kyc': kyc,
        'documents': documents,
        'payout_method': payout_method,
    }
    return render(request, 'admin_portal/kyc_detail.html', context)


from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.views.decorators.http import require_POST

from notifications.utils import send_notification
from notifications.models import NotificationType
from users.models import KYCDocument, KYCDocumentStatus, ProviderProfile, ProviderStatus


@staff_member_required(login_url='admin_portal:login')
def approve_kyc_view(request, provider_id):
    """Approve provider KYC with safety guardrails."""
    if request.method == 'POST':
        provider = get_object_or_404(ProviderProfile, id=provider_id)
        
        # Guardrail 1: Ensure KYC data exists and has uploaded documents
        if not hasattr(provider, 'kyc_data') or not provider.kyc_data.documents.exists():
            messages.error(
                request, 
                f"Cannot approve '{provider.business_name}'. No verification documents have been uploaded."
            )
            return redirect('admin_portal:kyc_detail', provider_id=provider_id)

        # Guardrail 2: Ensure ALL documents are individually approved first
        unapproved_docs = provider.kyc_data.documents.exclude(status=KYCDocumentStatus.APPROVED)
        if unapproved_docs.exists():
            count = unapproved_docs.count()
            messages.error(
                request, 
                f"Cannot approve '{provider.business_name}'. {count} document(s) are still pending or rejected."
            )
            return redirect('admin_portal:kyc_detail', provider_id=provider_id)

        # Update provider status safely within an atomic transaction
        with transaction.atomic():
            provider.status = ProviderStatus.ACTIVE
            provider.admin_rejection_reason = ""
            provider.verified_at = timezone.now()
            provider.save()

            # Notify user of full KYC approval
            send_notification(
                recipient=provider.user_profile.user,  # 👈 Fixed relationship lookup
                title="KYC Verification Approved",
                message="Congratulations! Your provider profile has been verified and activated.",
                notification_type=NotificationType.KYC_APPROVED,
                metadata={"provider_id": str(provider.id), "screen": "PROVIDER_PROFILE"}
            )

        messages.success(request, f"Provider '{provider.business_name}' has been approved successfully.")
        return redirect('admin_portal:kyc_list')

    return redirect('admin_portal:kyc_detail', provider_id=provider_id)


@staff_member_required(login_url='admin_portal:login')
def reject_kyc_view(request, provider_id):
    """Reject overall provider KYC while preserving individual document states."""
    if request.method == 'POST':
        provider = get_object_or_404(ProviderProfile, id=provider_id)
        rejection_reason = request.POST.get('rejection_reason', '').strip()

        if not rejection_reason:
            messages.error(request, "A rejection reason is required.")
            return redirect('admin_portal:kyc_detail', provider_id=provider_id)

        with transaction.atomic():
            # Update provider status and set main rejection reason
            provider.status = ProviderStatus.REJECTED
            provider.admin_rejection_reason = rejection_reason
            provider.save()

            # Optional: Ensure any remaining PENDING documents get marked as REJECTED
            if hasattr(provider, 'kyc_data'):
                provider.kyc_data.documents.filter(
                    status=KYCDocumentStatus.PENDING
                ).update(
                    status=KYCDocumentStatus.REJECTED,
                    rejection_note=rejection_reason
                )

            # Notify user of profile rejection
            send_notification(
                recipient=provider.user_profile.user,  # 👈 Fixed relationship lookup
                title="KYC Verification Update",
                message=f"Your KYC submission was rejected: {rejection_reason}",
                notification_type=NotificationType.KYC_REJECTED,
                metadata={
                    "provider_id": str(provider.id),
                    "rejection_reason": rejection_reason,
                    "screen": "KYC_DETAILS"
                }
            )

        messages.warning(request, f"Provider '{provider.business_name}' KYC has been rejected.")
        return redirect('admin_portal:kyc_list')

    return redirect('admin_portal:kyc_detail', provider_id=provider_id)


@require_POST
def review_document_view(request, doc_id):
    document = get_object_or_404(KYCDocument, id=doc_id)
    action = request.POST.get('action')
    provider = document.kyc.provider

    with transaction.atomic():
        if action == 'approve':
            document.status = KYCDocumentStatus.APPROVED
            document.rejection_note = ""
            document.save()

            send_notification(
                recipient=provider.user_profile.user,  # 👈 Fixed relationship lookup
                title="Document Approved",
                message=f"Your document '{document.get_document_type_display()}' was approved.",
                notification_type=NotificationType.SYSTEM,
                metadata={"document_id": str(document.id), "document_type": document.document_type}
            )
            messages.success(request, f"Document '{document.get_document_type_display()}' approved.")

        elif action == 'reject':
            document.status = KYCDocumentStatus.REJECTED
            document.rejection_note = request.POST.get('rejection_note', '').strip()
            document.save()

            send_notification(
                recipient=provider.user_profile.user,  # 👈 Fixed relationship lookup
                title="Document Action Required",
                message=f"Your document '{document.get_document_type_display()}' was rejected: {document.rejection_note}",
                notification_type=NotificationType.KYC_REJECTED,
                metadata={
                    "document_id": str(document.id),
                    "document_type": document.document_type,
                    "rejection_note": document.rejection_note
                }
            )
            messages.warning(request, f"Document '{document.get_document_type_display()}' rejected.")

    return redirect('admin_portal:kyc_detail', provider_id=provider.id)


from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib import messages
from services.models import StayService, RideService, GoService, ServiceStatus


MODEL_MAP = {
    "stay": StayService,
    "ride": RideService,
    "go": GoService,
}


@staff_member_required
def services_list(request):
    """Lists services filtered by status tab (defaults to PENDING_APPROVAL)."""
    selected_status = request.GET.get("status", ServiceStatus.PENDING_APPROVAL)
    
    # Query datasets based on status parameter (or 'ALL')
    if selected_status == "ALL":
        stays = StayService.objects.select_related("organization").all()
        rides = RideService.objects.select_related("organization").all()
        gos = GoService.objects.select_related("organization").all()
    else:
        stays = StayService.objects.filter(status=selected_status).select_related("organization")
        rides = RideService.objects.filter(status=selected_status).select_related("organization")
        gos = GoService.objects.filter(status=selected_status).select_related("organization")

    # Counts for tab badges
    counts = {
        "pending": StayService.objects.filter(status=ServiceStatus.PENDING_APPROVAL).count() +
                   RideService.objects.filter(status=ServiceStatus.PENDING_APPROVAL).count() +
                   GoService.objects.filter(status=ServiceStatus.PENDING_APPROVAL).count(),
        "approved": StayService.objects.filter(status=ServiceStatus.APPROVED).count() +
                    RideService.objects.filter(status=ServiceStatus.APPROVED).count() +
                    GoService.objects.filter(status=ServiceStatus.APPROVED).count(),
        "rejected": StayService.objects.filter(status=ServiceStatus.REJECTED).count() +
                    RideService.objects.filter(status=ServiceStatus.REJECTED).count() +
                    GoService.objects.filter(status=ServiceStatus.REJECTED).count(),
        "draft_inactive": StayService.objects.filter(status__in=[ServiceStatus.DRAFT, ServiceStatus.INACTIVE]).count() +
                          RideService.objects.filter(status__in=[ServiceStatus.DRAFT, ServiceStatus.INACTIVE]).count() +
                          GoService.objects.filter(status__in=[ServiceStatus.DRAFT, ServiceStatus.INACTIVE]).count(),
        "all": StayService.objects.count() + RideService.objects.count() + GoService.objects.count(),
    }

    context = {
        "stays": stays,
        "rides": rides,
        "gos": gos,
        "selected_status": selected_status,
        "counts": counts,
        "ServiceStatus": ServiceStatus,
    }
    return render(request, "admin_portal/services_list.html", context)


@staff_member_required
def service_detail(request, service_type, pk):
    """Detailed inspection view for a specific service."""
    model = MODEL_MAP.get(service_type)
    if not model:
        messages.error(request, "Invalid service category.")
        return redirect("admin_portal:services_list")

    service = get_object_or_404(model.objects.select_related("organization"), pk=pk)

    context = {
        "service": service,
        "service_type": service_type,
        "ServiceStatus": ServiceStatus,
    }
    return render(request, "admin_portal/service_detail.html", context)

from django.shortcuts import render, redirect, get_object_or_404

@staff_member_required
def approve_service(request, service_type, pk):
    """Approves, rejects, or updates status for a specified service."""
    model = MODEL_MAP.get(service_type)
    if not model:
        messages.error(request, "Invalid service category.")
        return redirect("admin_portal:services_list")

    service = get_object_or_404(model, pk=pk)

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "approve":
            service.status = ServiceStatus.APPROVED
            messages.success(request, f"Service '{service.title}' has been approved and published.")
        elif action == "reject":
            service.status = ServiceStatus.REJECTED
            messages.warning(request, f"Service '{service.title}' has been rejected.")
        elif action == "suspend":
            service.status = ServiceStatus.SUSPENDED
            messages.info(request, f"Service '{service.title}' has been suspended.")

        service.save()

    # Redirect back to where the user came from or fallback to detail
    next_url = request.POST.get("next") or request.META.get("HTTP_REFERER")
    return redirect(next_url or "admin_portal:services_list")










from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib import messages
from django.db import transaction
from django.utils import timezone
from django.views.decorators.http import require_POST

from users.models import UserVerification, VerificationStatus
from notifications.utils import send_notification
from notifications.models import NotificationType

@staff_member_required(login_url='admin_portal:login')
def user_verification_list_view(request):
    """Lists user identity verification submissions filtered by status."""
    selected_status = request.GET.get('status', VerificationStatus.PENDING)
    
    if selected_status == "ALL":
        verifications = UserVerification.objects.select_related('user_profile__user').order_by('-updated_at')
    else:
        verifications = UserVerification.objects.filter(
            status=selected_status
        ).select_related('user_profile__user').order_by('-updated_at')

    counts = {
        'pending': UserVerification.objects.filter(status=VerificationStatus.PENDING).count(),
        'approved': UserVerification.objects.filter(status=VerificationStatus.APPROVED).count(),
        'rejected': UserVerification.objects.filter(status=VerificationStatus.REJECTED).count(),
        'all': UserVerification.objects.count(),
    }

    context = {
        'verifications': verifications,
        'selected_status': selected_status,
        'counts': counts,
        'VerificationStatus': VerificationStatus,
    }
    return render(request, 'admin_portal/user_verification_list.html', context)


@staff_member_required(login_url='admin_portal:login')
def user_verification_detail_view(request, verification_id):
    """Detailed inspection view for a specific user's submitted ID documents."""
    verification = get_object_or_404(
        UserVerification.objects.select_related('user_profile__user'),
        id=verification_id
    )

    context = {
        'verification': verification,
        'VerificationStatus': VerificationStatus,
    }
    return render(request, 'admin_portal/user_verification_detail.html', context)


@staff_member_required(login_url='admin_portal:login')
@require_POST
def review_user_verification_view(request, verification_id):
    """Action endpoint to approve or reject a user's identity verification."""
    verification = get_object_or_404(UserVerification, id=verification_id)
    action = request.POST.get('action')
    user = verification.user_profile.user

    with transaction.atomic():
        if action == 'approve':
            verification.status = VerificationStatus.APPROVED
            verification.rejection_reason = ""
            verification.reviewed_at = timezone.now()
            verification.reviewed_by = request.user
            verification.save()

            send_notification(
                recipient=user,
                title="Identity Verification Approved",
                message="Your identity verification has been approved. You now have full access to high-value bookings.",
                notification_type=NotificationType.SYSTEM,
                metadata={"verification_id": str(verification.id), "screen": "ACCOUNT"}
            )
            messages.success(request, f"Identity verification for {user.email} has been approved.")

        elif action == 'reject':
            rejection_reason = request.POST.get('rejection_reason', '').strip()
            if not rejection_reason:
                messages.error(request, "A rejection reason is required when rejecting verification.")
                return redirect('admin_portal:user_verification_detail', verification_id=verification.id)

            verification.status = VerificationStatus.REJECTED
            verification.rejection_reason = rejection_reason
            verification.reviewed_at = timezone.now()
            verification.reviewed_by = request.user
            verification.save()

            send_notification(
                recipient=user,
                title="Identity Verification Action Required",
                message=f"Your identity verification was rejected: {rejection_reason}",
                notification_type=NotificationType.SYSTEM,
                metadata={
                    "verification_id": str(verification.id),
                    "rejection_reason": rejection_reason,
                    "screen": "IDENTITY_VERIFICATION"
                }
            )
            messages.warning(request, f"Identity verification for {user.email} was rejected.")

    return redirect('admin_portal:user_verification_list')