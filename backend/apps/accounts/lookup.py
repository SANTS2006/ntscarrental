"""Finding accounts by email.

One email address may have a separate account with each rental company, and one platform account. Which one is
meant comes from the company website the request was made on (X-Tenant-Slug).
"""
from .models import User


def accounts_for(email: str, site=None):
    """Every account an email could mean. On a company website: that company's, else the platform's."""
    found = User.objects.filter(email=email.lower().strip()).select_related("tenant")
    if site is None:
        return list(found.order_by("tenant__name"))
    here = list(found.filter(tenant=site))
    return here or list(found.filter(tenant__isnull=True))


def account_for(email: str, site=None):
    """The single account meant, or None when there is none or it cannot be told apart."""
    matches = accounts_for(email, site)
    if site is None:
        platform = [u for u in matches if u.tenant_id is None]
        matches = platform or matches
    return matches[0] if len(matches) == 1 else None


def email_taken(email: str, tenant, *, exclude=None) -> bool:
    found = User.objects.filter(email=email.lower().strip(), tenant=tenant)
    return found.exclude(pk=exclude).exists() if exclude else found.exists()
