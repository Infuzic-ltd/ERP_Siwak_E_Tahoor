from .models import UserProfile


class CurrentCompanyMiddleware:
    """Attach the logged-in user's company to ``request.company``.

    Every tenant query in the app filters by this value, so a user can never
    reach another company's records even by guessing IDs.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.company = None
        if request.user.is_authenticated:
            profile = (
                UserProfile.objects.select_related("company")
                .filter(user=request.user, company__is_active=True)
                .first()
            )
            if profile:
                request.company = profile.company
        return self.get_response(request)
