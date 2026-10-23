from django.urls import path
from .views import(
    ProviderMeDetailsView, 
    ProviderImageUploadView, 
    SendProviderInviteView,
    SearchApprovedProvidersView,
    AcceptProviderInviteView,
    OrganizationMembersListView,
    DeclineProviderInviteView,
    LeaveOrganizationView, 
    RemoveOrganizationMemberView,
    ToggleDriverOnlineStatusView
    )

urlpatterns = [
    path('me/details/', ProviderMeDetailsView.as_view(), name='provider-me-details'),
    path("upload-images/", ProviderImageUploadView.as_view(), name="provider-upload-images"),

    path("search/", SearchApprovedProvidersView.as_view(), name="search-providers"),
    path("send/", SendProviderInviteView.as_view(), name="invite-provider"),

    path("invitations/<uuid:invitation_id>/accept/", AcceptProviderInviteView.as_view(), name="accept-provider-invite",),

    path("invitations/<uuid:invitation_id>/decline/",DeclineProviderInviteView.as_view(),name="decline-provider-invite",),

    path("members/",OrganizationMembersListView.as_view(),name="organization-members-list",),

    path(
        "leave/",
        LeaveOrganizationView.as_view(),
        name="leave-organization",
    ),
    path(
        "members/<uuid:member_id>/remove/",
        RemoveOrganizationMemberView.as_view(),
        name="remove-organization-member",
    ),

    path('me/status/', ToggleDriverOnlineStatusView.as_view(), name='provider-toggle-status'),
]