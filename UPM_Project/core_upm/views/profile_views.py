from io import BytesIO

from django.db import transaction
from django.http import HttpResponse
from django.urls import reverse
from PIL import Image, ImageOps, UnidentifiedImageError
from rest_framework import serializers
from rest_framework.exceptions import NotFound
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core_upm.models.user import UserProfile, UserProfilePhoto


class AccountProfileSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source="user.username", read_only=True)
    email = serializers.EmailField(source="user.email", read_only=True)
    first_name = serializers.CharField(source="user.first_name", max_length=150, allow_blank=True, required=False)
    last_name = serializers.CharField(source="user.last_name", max_length=150, allow_blank=True, required=False)
    photo_url = serializers.SerializerMethodField()

    class Meta:
        model = UserProfile
        fields = (
            "username", "email", "first_name", "last_name", "full_name",
            "student_id", "university", "major", "academic_year", "language", "theme", "photo_url",
        )
        read_only_fields = ("full_name",)

    def get_photo_url(self, profile):
        if UserProfilePhoto.objects.filter(profile=profile).exists():
            return reverse("account-profile-photo")
        return None

    def update(self, profile, validated_data):
        user_fields = validated_data.pop("user", {})
        if user_fields:
            user = profile.user
            for field, value in user_fields.items():
                setattr(user, field, value)
            user.save(update_fields=list(user_fields))
            validated_data["full_name"] = (user.get_full_name() or user.username)[:255]
        for field, value in validated_data.items():
            setattr(profile, field, value)
        if validated_data:
            profile.save(update_fields=list(validated_data))
        return profile


class AccountProfileView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        profile, _ = UserProfile.objects.get_or_create(
            user=request.user, defaults={"full_name": request.user.username},
        )
        return Response(AccountProfileSerializer(profile).data)

    @transaction.atomic
    def patch(self, request):
        profile, _ = UserProfile.objects.select_for_update().get_or_create(
            user=request.user, defaults={"full_name": request.user.username},
        )
        serializer = AccountProfileSerializer(profile, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class ProfilePhotoUploadSerializer(serializers.Serializer):
    photo = serializers.FileField()

    def validate_photo(self, upload):
        if upload.size > 768 * 1024:
            raise serializers.ValidationError("Photo must be at most 768 KiB.")
        try:
            with Image.open(upload, formats=("JPEG", "PNG", "WEBP")) as source:
                if source.width * source.height > 16_000_000:
                    raise serializers.ValidationError("Photo dimensions are too large.")
                # Re-encode the decoded pixels so upload metadata is discarded.
                image = ImageOps.exif_transpose(source).convert("RGB")
                image.thumbnail((512, 512))
                output = BytesIO()
                image.save(output, format="JPEG", quality=85)
                return output.getvalue()
        except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError) as exc:
            raise serializers.ValidationError("Upload a valid JPEG, PNG or WebP image.") from exc


class AccountProfilePhotoView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        photo = UserProfilePhoto.objects.filter(profile_id=request.user.pk).first()
        if photo is None:
            raise NotFound("No profile photo.")
        return HttpResponse(
            bytes(photo.content), content_type="image/jpeg",
            headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
        )

    def put(self, request):
        serializer = ProfilePhotoUploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        profile, _ = UserProfile.objects.get_or_create(
            user=request.user, defaults={"full_name": request.user.username},
        )
        UserProfilePhoto.objects.update_or_create(
            profile=profile, defaults={"content": serializer.validated_data["photo"]},
        )
        return Response({"photo_url": reverse("account-profile-photo")})

    def delete(self, request):
        UserProfilePhoto.objects.filter(profile_id=request.user.pk).delete()
        return Response(status=204)
