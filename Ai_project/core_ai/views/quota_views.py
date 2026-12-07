from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core_ai.ai_engine.errors import GatewayUnavailable
from core_ai.ai_engine.quota_snapshot import QuotaSnapshots
from core_ai.authentication import UpmJWTAuthentication


class QuotaMeView(APIView):
    authentication_classes = (UpmJWTAuthentication,)
    permission_classes = (IsAuthenticated,)

    @method_decorator(never_cache)
    def get(self, request):
        try:
            return Response(QuotaSnapshots().for_owner(request.user.id))
        except GatewayUnavailable:
            return Response(
                {"error": {"code": "environment_error", "message": "Quota usage is unavailable."}},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
