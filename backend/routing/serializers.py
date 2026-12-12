"""DRF serializers for route weather analysis."""
from __future__ import annotations

from datetime import datetime, timezone
from rest_framework import serializers


class AnalyzeRequestSerializer(serializers.Serializer):
    origin = serializers.JSONField()
    destination = serializers.JSONField()
    departure_iso = serializers.CharField()
    load_lb = serializers.FloatField()
    spacing_mi = serializers.ChoiceField(choices=[10, 25, 50], default=25)
    scenario = serializers.ChoiceField(choices=["live", "storm"], default="live")

    def _validate_location(self, value, field_name: str):
        if isinstance(value, str):
            cleaned = value.strip()
            if not cleaned:
                raise serializers.ValidationError(f"{field_name} cannot be empty.")
            return cleaned
        if isinstance(value, (list, tuple)) and len(value) == 2:
            try:
                lng, lat = float(value[0]), float(value[1])
            except (TypeError, ValueError) as exc:
                raise serializers.ValidationError(f"{field_name} coordinates must be numeric [lng, lat].") from exc
            if not (-180 <= lng <= 180 and -90 <= lat <= 90):
                raise serializers.ValidationError(f"{field_name} coordinates out of range.")
            return (lng, lat)
        if isinstance(value, dict) and "lng" in value and "lat" in value:
            try:
                lng, lat = float(value["lng"]), float(value["lat"])
            except (TypeError, ValueError) as exc:
                raise serializers.ValidationError(f"{field_name} lng/lat must be numeric.") from exc
            if not (-180 <= lng <= 180 and -90 <= lat <= 90):
                raise serializers.ValidationError(f"{field_name} coordinates out of range.")
            return (lng, lat)
        raise serializers.ValidationError(
            f"{field_name} must be an address string or [lng, lat] coordinates."
        )

    def validate_origin(self, value):
        return self._validate_location(value, "origin")

    def validate_destination(self, value):
        return self._validate_location(value, "destination")

    def validate_departure_iso(self, value):
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise serializers.ValidationError("departure_iso must be a valid ISO-8601 datetime.") from exc
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)

    def validate_load_lb(self, value):
        if value <= 0:
            raise serializers.ValidationError("load_lb must be greater than 0.")
        if value > 200_000:
            raise serializers.ValidationError("load_lb cannot exceed 200,000 lb.")
        return float(value)

    def validate(self, attrs):
        origin = attrs["origin"]
        destination = attrs["destination"]
        if isinstance(origin, str) and isinstance(destination, str):
            if origin.lower() == destination.lower():
                raise serializers.ValidationError(
                    {"destination": ["Destination must differ from origin."]}
                )
        elif isinstance(origin, tuple) and isinstance(destination, tuple):
            if abs(origin[0] - destination[0]) < 1e-4 and abs(origin[1] - destination[1]) < 1e-4:
                raise serializers.ValidationError(
                    {"destination": ["Destination coordinates must differ from origin."]}
                )
        return attrs


class HeatmapRequestSerializer(serializers.Serializer):
    geometries = serializers.ListField(
        child=serializers.ListField(
            child=serializers.ListField(
                child=serializers.FloatField(),
                min_length=2,
                max_length=2,
            ),
            min_length=2,
        ),
        min_length=1,
        max_length=3,
    )
    max_duration_s = serializers.FloatField(min_value=1.0)
    load_lb = serializers.FloatField()
    departure_iso = serializers.CharField()
    scenario = serializers.ChoiceField(choices=["live", "storm"], default="live")

    def validate_departure_iso(self, value):
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise serializers.ValidationError("departure_iso must be a valid ISO-8601 datetime.") from exc
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)

    def validate_load_lb(self, value):
        if value <= 0:
            raise serializers.ValidationError("load_lb must be greater than 0.")
        if value > 200_000:
            raise serializers.ValidationError("load_lb cannot exceed 200,000 lb.")
        return float(value)
