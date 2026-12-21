from rest_framework import serializers

from apps.inventory.models import Product


class PublicProductSerializer(serializers.ModelSerializer):
    category = serializers.CharField(source="category.name", read_only=True)
    unit = serializers.CharField(source="unit.code", read_only=True)
    in_stock = serializers.SerializerMethodField()

    class Meta:
        model = Product
        fields = [
            "id", "name", "sku", "barcode", "description",
            "category", "brand", "unit",
            "selling_price", "wholesale_price", "tax_rate",
            "stock_on_hand", "in_stock", "image",
        ]

    def get_in_stock(self, obj):
        return obj.stock_on_hand > 0


class PublicOrderLineSerializer(serializers.Serializer):
    product_id = serializers.IntegerField()
    quantity = serializers.DecimalField(max_digits=18, decimal_places=3)


class PublicOrderSerializer(serializers.Serializer):
    customer_name = serializers.CharField(max_length=200)
    phone = serializers.CharField(max_length=50)
    email = serializers.EmailField(required=False, allow_blank=True)
    address = serializers.CharField(required=False, allow_blank=True)
    note = serializers.CharField(required=False, allow_blank=True)
    lines = PublicOrderLineSerializer(many=True)