from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from routing.serializers import AnalyzeRequestSerializer, HeatmapRequestSerializer
from routing.services.analyze import run_analyze
from routing.services.heatmap import generate_heatmap
from routing.services.mapbox import MapboxError, geocode
from routing.services.weather import WeatherError


@api_view(["GET"])
def health(request):
    """Health check endpoint."""
    return Response({"status": "ok"})


@api_view(["GET"])
def geocode_view(request):
    """Autocomplete geocoding endpoint."""
    q = (request.query_params.get("q") or "").strip()
    if not q:
        return Response({"suggestions": []})
    try:
        suggestions = [s.to_dict() for s in geocode(q, limit=5)]
        return Response({"suggestions": suggestions})
    except MapboxError as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)


@api_view(["POST"])
def analyze(request):
    """Analyze up to 3 routes for weather risk and recommend the safest route."""
    serializer = AnalyzeRequestSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(
            {"errors": serializer.errors},
            status=status.HTTP_422_UNPROCESSABLE_ENTITY,
        )

    try:
        result = run_analyze(serializer.validated_data)
        return Response(result, status=status.HTTP_200_OK)
    except ValueError as exc:
        return Response(
            {"errors": {"non_field_errors": [str(exc)]}},
            status=status.HTTP_422_UNPROCESSABLE_ENTITY,
        )
    except (MapboxError, WeatherError) as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)


@api_view(["POST"])
def heatmap(request):
    """Return a GeoJSON FeatureCollection of 0..48h corridor weather risk."""
    serializer = HeatmapRequestSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(
            {"errors": serializer.errors},
            status=status.HTTP_422_UNPROCESSABLE_ENTITY,
        )

    data = serializer.validated_data
    try:
        geojson = generate_heatmap(
            geometries=data["geometries"],
            max_duration_s=data["max_duration_s"],
            load_lb=data["load_lb"],
            departure_utc=data["departure_iso"],
            scenario=data["scenario"],
        )
        return Response(geojson, status=status.HTTP_200_OK)
    except WeatherError as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)
