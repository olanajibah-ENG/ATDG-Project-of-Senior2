import { useEffect, useState } from 'react';
import apiClient from '../../services/apiClient';
import { formatApiError } from '../../services/api.service';

const PROFILE_URL = '/api/upm/account/profile/';
const PHOTO_URL = `${PROFILE_URL}photo/`;

export interface ProfileFields {
    firstName: string;
    lastName: string;
    studentId: string;
    university: string;
    major: string;
    academicYear: string;
}

interface AccountProfile {
    first_name: string;
    last_name: string;
    full_name: string;
    email: string;
    student_id: string;
    university: string;
    major: string;
    academic_year: string;
    photo_url: string | null;
}

export function useAccountProfile(accountId: string | undefined) {
    const [profile, setProfile] = useState<AccountProfile | null>(null);
    const [photo, setPhoto] = useState<string | null>(null);
    const [loadError, setLoadError] = useState('');
    const [reloadCount, setReloadCount] = useState(0);

    useEffect(() => {
        setProfile(null);
        setLoadError('');
        if (!accountId) return;
        const controller = new AbortController();
        apiClient.get<AccountProfile>(PROFILE_URL, { signal: controller.signal })
            .then(({ data }) => { if (!controller.signal.aborted) setProfile(data); })
            .catch(error => { if (!controller.signal.aborted) setLoadError(formatApiError(error)); });
        return () => controller.abort();
    }, [accountId, reloadCount]);

    useEffect(() => {
        setPhoto(null);
        if (!profile?.photo_url) return;
        const controller = new AbortController();
        let objectUrl: string | undefined;
        apiClient.get<Blob>(PHOTO_URL, { responseType: 'blob', signal: controller.signal })
            .then(({ data }) => {
                if (controller.signal.aborted) return;
                objectUrl = URL.createObjectURL(data);
                setPhoto(objectUrl);
            })
            .catch(() => { /* Keep the account initial visible if the photo cannot be loaded. */ });
        return () => {
            controller.abort();
            if (objectUrl) URL.revokeObjectURL(objectUrl);
        };
    }, [profile]);

    async function save(fields: ProfileFields, photoChange: File | null | undefined) {
        const previous = profile;
        const changes = {
            first_name: fields.firstName,
            last_name: fields.lastName,
            student_id: fields.studentId,
            university: fields.university,
            major: fields.major,
            academic_year: fields.academicYear,
        };
        const patch = Object.fromEntries(
            (Object.keys(changes) as (keyof typeof changes)[])
                .filter(key => changes[key] !== previous?.[key])
                .map(key => [key, changes[key]]),
        );
        const { data } = await apiClient.patch<AccountProfile>(PROFILE_URL, patch);
        if (photoChange === null) {
            await apiClient.delete(PHOTO_URL);
            data.photo_url = null;
        } else if (photoChange) {
            const body = new FormData();
            body.append('photo', photoChange);
            const response = await apiClient.put<Pick<AccountProfile, 'photo_url'>>(PHOTO_URL, body);
            data.photo_url = response.data.photo_url;
        }
        setProfile(data);
    }

    return { profile, photo, loadError, reload: () => setReloadCount(count => count + 1), save };
}
