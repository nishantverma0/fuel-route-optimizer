"""
views.py
"""

import logging
from django.shortcuts import render
from rest_framework.views import APIView
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework import status
from drf_spectacular.utils import extend_schema, OpenApiExample, inline_serializer
from rest_framework import serializers

from .serializers import RouteRequestSerializer
from .routing import plan_route
from .fuel_data import all_stations

logger = logging.getLogger(__name__)

def index(request):
    return render(request, 'index.html') 

class RouteView(APIView):

    @extend_schema(
        request=inline_serializer(
            name='RouteRequest',
            fields={
                'start': serializers.CharField(),
                'finish': serializers.CharField(),
            }
        ),
        responses={200: inline_serializer(
            name='RouteResponse',
            fields={
                'start': serializers.DictField(),
                'finish': serializers.DictField(),
                'route': serializers.DictField(),
                'fuel_stops': serializers.ListField(),
                'summary': serializers.DictField(),
                'map_waypoints': serializers.ListField(),
            }
        )},
        examples=[
            OpenApiExample(
                'Chicago to Dallas',
                value={'start': 'Chicago, IL', 'finish': 'Dallas, TX'},
                request_only=True,
            )
        ],
        description='Plan a fuel-optimal road trip route within the USA.',
    )
    def post(self, request: Request) -> Response:
        serializer = RouteRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(
                {'errors': serializer.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )

        start = serializer.validated_data['start']
        finish = serializer.validated_data['finish']

        try:
            result = plan_route(start, finish)
        except ValueError as exc:
            logger.warning('plan_route ValueError: %s', exc)
            return Response(
                {'error': str(exc)},
                status=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )
        except Exception as exc:
            logger.exception('plan_route unexpected error: %s', exc)
            return Response(
                {'error': 'An unexpected error occurred while planning the route.'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        return Response(result, status=status.HTTP_200_OK)


class HealthView(APIView):

    @extend_schema(
        responses={200: inline_serializer(
            name='HealthResponse',
            fields={
                'status': serializers.CharField(),
                'fuel_stations_loaded': serializers.IntegerField(),
            }
        )},
        description='Health check — also warms the in-memory fuel station cache.',
    )
    def get(self, request: Request) -> Response:
        stations = all_stations()
        return Response({
            'status': 'ok',
            'fuel_stations_loaded': len(stations),
        })


class StationsView(APIView):

    @extend_schema(
        responses={200: inline_serializer(
            name='StationsResponse',
            fields={
                'count': serializers.IntegerField(),
                'stations': serializers.ListField(),
            }
        )},
        description='Return all loaded fuel stations.',
    )
    def get(self, request: Request) -> Response:
        stations = all_stations()
        clean = [
            {k: v for k, v in s.items() if not k.startswith('_')}
            for s in stations
        ]
        return Response({'count': len(clean), 'stations': clean})