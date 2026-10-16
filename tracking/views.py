from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
import redis
from django.conf import settings

r = redis.from_url(getattr(settings, "REDIS_URL", "redis://127.0.0.1:6379/0"), decode_responses=True)

class NearbyDriversView(APIView):
    def get(self, request):
        lat = request.query_params.get('lat')
        lng = request.query_params.get('lng')
        radius = request.query_params.get('radius', 5)

        print(f"[API SEARCH REQUEST] Query params -> Lat: {lat}, Lng: {lng}, Radius: {radius}km")

        if not lat or not lng:
            return Response({"error": "Latitude and Longitude required"}, status=status.HTTP_400_BAD_REQUEST)

        try:
            nearby_drivers = r.geosearch(
                name="drivers_locations",
                longitude=float(lng),
                latitude=float(lat),
                radius=float(radius),
                unit="km",
                withcoord=True,
                withdist=True
            )
            print(f"[API SEARCH SUCCESS] Found {len(nearby_drivers)} driver(s) in Redis: {nearby_drivers}")
        except Exception as e:
            print(f"[API SEARCH ERROR] Redis geosearch failed: {e}")
            return Response({"error": str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        results = []
        for item in nearby_drivers:
            provider_id, distance, coords = item[0], item[1], item[2]
            results.append({
                "provider_id": provider_id,
                "distance_km": round(distance, 2),
                "longitude": coords[0],
                "latitude": coords[1]
            })

        return Response({"drivers": results}, status=status.HTTP_200_OK)