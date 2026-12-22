from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand
from django.db.models import Q

ROLE_SPECS = {
    "Administrator": None,
    "Business Owner": ["view", "add", "change", "delete"],
    "Manager": ["view", "add", "change", "delete"],
    "Accountant": ["view", "add", "change"],
    "Storekeeper": ["view", "add", "change"],
    "Cashier": ["view", "add"],
    "Salesperson": ["view", "add"],
}


class Command(BaseCommand):
    help = "Create role groups and assign permissions (no users created)."

    def handle(self, *args, **options):
        all_perms = Permission.objects.all()
        for role_name, actions in ROLE_SPECS.items():
            group, created = Group.objects.get_or_create(name=role_name)
            if actions is None:
                group.permissions.set(all_perms)
            else:
                permission_filter = Q()
                for action in actions:
                    permission_filter |= Q(codename__startswith=f"{action}_")
                group.permissions.set(all_perms.filter(permission_filter))
            status = "Created" if created else "Updated"
            self.stdout.write(self.style.SUCCESS(f"{status} role: {role_name}"))
