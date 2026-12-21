from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle

from apps.core.models import BusinessSettings
from apps.inventory.models import Product

from .auth import APIKeyAuthentication
from .serializers import PublicOrderSerializer, PublicProductSerializer


class PublicRateThrottle(AnonRateThrottle):
    rate = "60/min"


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def public_business_info(request):
    biz = BusinessSettings.get_solo()
    return Response({
        "business_name": biz.business_name,
        "address": biz.address,
        "phone": biz.phone,
        "email": biz.email,
        "currency": biz.default_currency,
    })


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def public_products(request):
    q = (request.GET.get("q") or "").strip()
    qs = Product.objects.filter(status=Product.STATUS_ACTIVE).select_related("category", "unit")
    if q:
        qs = qs.filter(name__icontains=q) | qs.filter(sku__icontains=q)
    serializer = PublicProductSerializer(qs[:100], many=True, context={"request": request})
    return Response({"results": serializer.data})


@api_view(["POST"])
@authentication_classes([APIKeyAuthentication])
@permission_classes([AllowAny])
def public_order_enquiry(request):
    """
    Receives an online order/enquiry from the website.
    Does NOT deduct stock automatically — ERP staff confirm the order.
    """
    serializer = PublicOrderSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data

    # Validate products exist and stock status
    issues = []
    for line in data["lines"]:
        prod = Product.objects.filter(pk=line["product_id"]).first()
        if not prod:
            issues.append(f"Product {line['product_id']} not found.")
        elif prod.stock_on_hand < line["quantity"]:
            issues.append(f"{prod.name}: requested {line['quantity']}, available {prod.stock_on_hand}.")

    return Response({
        "ok": True,
        "received": data,
        "stock_warnings": issues,
        "message": "Enquiry received. Metro Agro Hardware will contact you to confirm.",
    }, status=status.HTTP_201_CREATED)