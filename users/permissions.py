from rest_framework import permissions

class IsClientUser(permissions.BasePermission):
    """Allows access to endpoints intended for client activity."""
    def has_permission(self, request, view):
        return (
            request.user and 
            request.user.is_authenticated and 
            hasattr(request.user, 'profile') and 
            request.user.profile.is_client
        )


class IsProviderUser(permissions.BasePermission):
    """Allows access to endpoints requiring provider capabilities."""
    def has_permission(self, request, view):
        return (
            request.user and 
            request.user.is_authenticated and 
            hasattr(request.user, 'profile') and 
            request.user.profile.is_provider
        )


class IsApprovedProvider(permissions.BasePermission):
    """Allows access only to providers who have passed admin approval/KYC."""
    def has_permission(self, request, view):
        return (
            request.user and 
            request.user.is_authenticated and 
            hasattr(request.user, 'profile') and 
            request.user.profile.is_provider and
            request.user.profile.is_provider_approved
        )

# from rest_framework import permissions

# class IsClientUser(permissions.BasePermission):
#     """Allows access only to users registered as CLIENTs."""
#     def has_permission(self, request, view):
#         return (
#             request.user and 
#             request.user.is_authenticated and 
#             hasattr(request.user, 'profile') and 
#             request.user.profile.role == 'CLIENT'
#         )

# class IsProviderUser(permissions.BasePermission):
#     """Allows access only to users registered as PROVIDERs."""
#     def has_permission(self, request, view):
#         return (
#             request.user and 
#             request.user.is_authenticated and 
#             hasattr(request.user, 'profile') and 
#             request.user.profile.role == 'PROVIDER'
#         )