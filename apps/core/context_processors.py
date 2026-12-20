from .models import BusinessSettings


def business_context(request):
    biz = BusinessSettings.get_solo()
    return {
        "business": biz,
        "current_branch": getattr(request.user, "default_branch", None) if request.user.is_authenticated else None,
    }