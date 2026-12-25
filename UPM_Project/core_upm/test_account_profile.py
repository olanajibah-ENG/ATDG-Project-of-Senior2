from io import BytesIO

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image
from rest_framework.test import APITestCase


class AccountProfileTests(APITestCase):
    def setUp(self):
        self.owner = User.objects.create_user(username="owner", email="owner@example.com")
        self.other = User.objects.create_user(username="other")
        self.profile_url = reverse("account-profile")
        self.photo_url = reverse("account-profile-photo")
        self.client.force_authenticate(self.owner)

    def test_patch_persists_profile_for_the_authenticated_account(self):
        response = self.client.patch(self.profile_url, {
            "first_name": "Kamar", "last_name": "Test", "student_id": "0123",
            "university": "Example University", "major": "Engineering",
            "academic_year": "4", "language": "ar", "theme": "dark",
            "email": "other@example.com",
        }, format="json")
        self.assertEqual(response.status_code, 200)
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.get(self.profile_url).data["student_id"], "")
        self.client.force_authenticate(self.owner)
        data = self.client.get(self.profile_url).data
        self.assertEqual(data["full_name"], "Kamar Test")
        self.assertEqual(data["student_id"], "0123")
        self.assertEqual(data["university"], "Example University")
        self.assertEqual(data["theme"], "dark")
        self.assertEqual(data["email"], "owner@example.com")

    def test_photo_can_be_read_and_removed_only_by_its_owner(self):
        png = BytesIO()
        Image.new("RGB", (600, 200), "blue").save(png, "PNG")
        response = self.client.put(self.photo_url, {
            "photo": SimpleUploadedFile("avatar.png", png.getvalue(), content_type="image/png"),
        }, format="multipart")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get(self.profile_url).data["photo_url"], self.photo_url)
        photo = self.client.get(self.photo_url)
        self.assertEqual(photo["Content-Type"], "image/jpeg")
        with Image.open(BytesIO(photo.content)) as image:
            self.assertEqual(image.width, 512)

        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.get(self.photo_url).status_code, 404)
        self.assertEqual(self.client.delete(self.photo_url).status_code, 204)
        self.client.force_authenticate(self.owner)
        self.assertEqual(self.client.get(self.photo_url).status_code, 200)
        self.assertEqual(self.client.delete(self.photo_url).status_code, 204)
        self.assertIsNone(self.client.get(self.profile_url).data["photo_url"])

    def test_invalid_photo_and_preferences_are_rejected(self):
        response = self.client.put(self.photo_url, {
            "photo": SimpleUploadedFile("avatar.png", b"not an image", content_type="image/png"),
        }, format="multipart")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.get(self.photo_url).status_code, 404)
        self.assertEqual(
            self.client.patch(self.profile_url, {"theme": "invalid"}, format="json").status_code, 400,
        )

    def test_authentication_is_required(self):
        self.client.force_authenticate(user=None)
        self.assertEqual(self.client.get(self.profile_url).status_code, 401)
        self.assertEqual(self.client.get(self.photo_url).status_code, 401)
