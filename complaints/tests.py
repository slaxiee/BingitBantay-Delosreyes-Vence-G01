from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Complaint

User = get_user_model()
DT_FORMAT = '%Y-%m-%dT%H:%M'


def make_user(username, role):
    return User.objects.create_user(
        username=username,
        password='TestPass123!',
        role=role,
    )


def past_time_str(hours=1):
    when = timezone.localtime(timezone.now() - timedelta(hours=hours))
    return when.strftime(DT_FORMAT)


def future_time_str(days=1):
    when = timezone.localtime(timezone.now() + timedelta(days=days))
    return when.strftime(DT_FORMAT)


def valid_payload(**overrides):
    data = {
        'location': 'Purok 3, near Barangay Chapel',
        'incident_time': past_time_str(),
        'noise_type': 'videoke',
        'severity': 'high',
        'description': 'Loud videoke until past midnight every night.',
    }
    data.update(overrides)
    return data


class ComplaintCoreFeatureTests(TestCase):
    def setUp(self):
        self.resident1 = make_user('resident1', 'resident')
        self.resident2 = make_user('resident2', 'resident')
        self.tanod = make_user('tanod1', 'tanod')
        self.complaint = Complaint.objects.create(
            resident=self.resident1,
            location='Purok 1',
            incident_time=timezone.now() - timedelta(hours=2),
            noise_type='party',
            severity='medium',
            description='Loud party with speakers outside.',
        )

    # 1. login required
    def test_01_login_required_for_core_views(self):
        pk = self.complaint.pk
        urls = [
            reverse('my_complaints'),
            reverse('file_complaint'),
            reverse('edit_complaint', args=[pk]),
            reverse('delete_complaint', args=[pk]),
            reverse('manage_complaints'),
            reverse('review_complaint', args=[pk]),
        ]
        for url in urls:
            response = self.client.get(url)
            self.assertRedirects(
                response,
                f"{reverse('login')}?next={url}",
                fetch_redirect_response=False,
            )

    # 2. valid input
    def test_02_resident_can_file_valid_complaint(self):
        self.client.force_login(self.resident1)
        response = self.client.post(reverse('file_complaint'), valid_payload())
        self.assertRedirects(response, reverse('my_complaints'))
        self.assertEqual(Complaint.objects.filter(resident=self.resident1).count(), 2)

    # 3. invalid input
    def test_03_reject_future_incident_time_and_short_description(self):
        self.client.force_login(self.resident1)
        response = self.client.post(
            reverse('file_complaint'),
            valid_payload(incident_time=future_time_str(), description='short'),
        )
        self.assertEqual(response.status_code, 200)
        form = response.context['form']
        self.assertIn('incident_time', form.errors)
        self.assertIn('description', form.errors)
        self.assertEqual(Complaint.objects.count(), 1)

    # 4. blocked from another user's record (edit)
    def test_04_resident_blocked_from_editing_another_residents_complaint(self):
        self.client.force_login(self.resident2)
        url = reverse('edit_complaint', args=[self.complaint.pk])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url, valid_payload(location='Hacked')).status_code, 404)
        self.complaint.refresh_from_db()
        self.assertEqual(self.complaint.location, 'Purok 1')

    # 5. blocked from another user's record (delete)
    def test_05_resident_blocked_from_deleting_another_residents_complaint(self):
        self.client.force_login(self.resident2)
        response = self.client.post(reverse('delete_complaint', args=[self.complaint.pk]))
        self.assertEqual(response.status_code, 404)
        self.assertTrue(Complaint.objects.filter(pk=self.complaint.pk).exists())

    # 6. resident blocked from tanod queue
    def test_06_resident_cannot_access_tanod_review_queue(self):
        self.client.force_login(self.resident1)
        response = self.client.get(reverse('manage_complaints'))
        self.assertRedirects(response, reverse('dashboard_redirect'), fetch_redirect_response=False)
        response = self.client.get(reverse('review_complaint', args=[self.complaint.pk]))
        self.assertRedirects(response, reverse('dashboard_redirect'), fetch_redirect_response=False)

    # 7. tanod blocked from resident filing page
    def test_07_tanod_cannot_access_resident_filing_page(self):
        self.client.force_login(self.tanod)
        response = self.client.get(reverse('file_complaint'))
        self.assertRedirects(response, reverse('dashboard_redirect'), fetch_redirect_response=False)
        response = self.client.post(reverse('file_complaint'), valid_payload())
        self.assertRedirects(response, reverse('dashboard_redirect'), fetch_redirect_response=False)
        self.assertEqual(Complaint.objects.count(), 1)

    # 8. tanod can review and resolve
    def test_08_tanod_can_review_and_resolve_complaint(self):
        self.client.force_login(self.tanod)
        response = self.client.post(
            reverse('review_complaint', args=[self.complaint.pk]),
            {'status': 'resolved', 'staff_remarks': 'Warning issued to the household.'},
        )
        self.assertRedirects(response, reverse('manage_complaints'))
        self.complaint.refresh_from_db()
        self.assertEqual(self.complaint.status, 'resolved')
        self.assertEqual(self.complaint.staff_remarks, 'Warning issued to the household.')

    # 9. locked after review
    def test_09_resident_locked_from_editing_after_review(self):
        self.complaint.status = 'under_review'
        self.complaint.save()
        self.client.force_login(self.resident1)
        response = self.client.post(
            reverse('edit_complaint', args=[self.complaint.pk]),
            valid_payload(location='Changed Location'),
        )
        self.assertRedirects(response, reverse('my_complaints'))
        self.complaint.refresh_from_db()
        self.assertEqual(self.complaint.location, 'Purok 1')

    # 10. delete confirmation + invalid id
    def test_10_delete_requires_post_and_nonexistent_id_returns_404(self):
        self.client.force_login(self.resident1)
        url = reverse('delete_complaint', args=[self.complaint.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'complaints/complaint_confirm_delete.html')
        self.assertTrue(Complaint.objects.filter(pk=self.complaint.pk).exists())

        missing = self.client.get(reverse('delete_complaint', args=[99999]))
        self.assertEqual(missing.status_code, 404)