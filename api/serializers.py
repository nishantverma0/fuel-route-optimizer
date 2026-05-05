from rest_framework import serializers


class RouteRequestSerializer(serializers.Serializer):
    start = serializers.CharField(
        max_length=300,
        help_text='Starting location within the USA (e.g. "New York, NY")',
    )
    finish = serializers.CharField(
        max_length=300,
        help_text='Destination location within the USA (e.g. "Los Angeles, CA")',
    )

    def validate_start(self, value: str) -> str:
        v = value.strip()
        if not v:
            raise serializers.ValidationError('start must not be empty.')
        return v

    def validate_finish(self, value: str) -> str:
        v = value.strip()
        if not v:
            raise serializers.ValidationError('finish must not be empty.')
        return v

    def validate(self, data):
        if data['start'].lower() == data['finish'].lower():
            raise serializers.ValidationError(
                'start and finish must be different locations.'
            )
        return data


class FuelStopSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    address = serializers.CharField()
    city = serializers.CharField()
    state = serializers.CharField()
    price_per_gallon = serializers.FloatField()
    lat = serializers.FloatField()
    lon = serializers.FloatField()
    distance_along_route_miles = serializers.FloatField()
    distance_from_prev_stop_miles = serializers.FloatField()
    gallons_purchased = serializers.FloatField()
    cost_at_stop = serializers.FloatField()


class RouteResponseSerializer(serializers.Serializer):
    start = serializers.DictField()
    finish = serializers.DictField()
    route = serializers.DictField()
    fuel_stops = FuelStopSerializer(many=True)
    summary = serializers.DictField()
    map_waypoints = serializers.ListField()
