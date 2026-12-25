import React, { useState, useRef, useEffect, type ChangeEvent } from 'react';
import { Camera, X, Save, User, GraduationCap, MapPin, BookOpen, Calendar, Trash2 } from 'lucide-react';
import { useToast } from '../Toast/Toast';

import { formatApiError } from '../../services/api.service';
import { type ProfileFields, type useAccountProfile } from './useAccountProfile';

interface ProfileModalProps {
    isOpen: boolean;
    onClose: () => void;
    account: ReturnType<typeof useAccountProfile>;
}

const ProfileModal: React.FC<ProfileModalProps> = ({ isOpen, onClose, account }) => {
    const { showToast } = useToast();
    const { profile, photo } = account;
    const [profileData, setProfileData] = useState<ProfileFields>({
        firstName: '', lastName: '', studentId: '', university: '', major: '', academicYear: '',
    });
    const [photoChange, setPhotoChange] = useState<File | null>();
    const [localPreview, setLocalPreview] = useState<string | null>(null);
    const [isLoading, setIsLoading] = useState(false);
    const [saveError, setSaveError] = useState('');
    const fileInputRef = useRef<HTMLInputElement>(null);

    useEffect(() => {
        if (!isOpen || !profile) return;
        setProfileData({
            firstName: profile.first_name,
            lastName: profile.last_name,
            studentId: profile.student_id,
            university: profile.university,
            major: profile.major,
            academicYear: profile.academic_year,
        });
        setPhotoChange(undefined);
        setSaveError('');
    }, [isOpen, profile]);

    useEffect(() => {
        if (!isOpen || !photoChange) {
            setLocalPreview(null);
            return;
        }
        const url = URL.createObjectURL(photoChange);
        setLocalPreview(url);
        return () => URL.revokeObjectURL(url);
    }, [isOpen, photoChange]);

    const previewImage = photoChange === undefined ? photo : photoChange ? localPreview : null;
    const close = () => { if (!isLoading) onClose(); };

    const handleInputChange = (e: ChangeEvent<HTMLInputElement | HTMLSelectElement>) => {
        const { name, value } = e.target;
        setProfileData(prev => ({ ...prev, [name]: value }));
    };

    const handleImageChange = (e: ChangeEvent<HTMLInputElement>) => {
        const file = e.target.files?.[0];
        e.target.value = '';
        if (!file) return;
        if (file.size > 768 * 1024) {
            showToast({ type: 'warning', title: 'Image too large', message: 'Choose a photo up to 768 KiB.' });
            return;
        }
        setPhotoChange(file);
    };

    const handleSubmit = async (e: React.FormEvent) => {
        e.preventDefault();
        if (!profile || isLoading) return;
        setIsLoading(true);
        setSaveError('');
        try {
            await account.save(profileData, photoChange);
            onClose();
        } catch (error) {
            setSaveError(formatApiError(error));
        } finally {
            setIsLoading(false);
        }
    };

    if (!isOpen) return null;

    return (
        <div className="modal-overlay" onClick={close}>
            <div className="modal-content profile-modal" onClick={(e) => e.stopPropagation()}>
                {/* Header */}
                <div className="profile-modal-header">
                    <h2>Profile Settings</h2>
                    <button
                        className="close-btn"
                        onClick={close}
                        title="Close"
                    >
                        <X size={24} />
                    </button>
                </div>

                <form onSubmit={handleSubmit} className="profile-form">
                    {account.loadError && (
                        <div role="alert">
                            {account.loadError}{' '}
                            <button type="button" onClick={account.reload}>Retry</button>
                        </div>
                    )}
                    {!profile && !account.loadError && <p role="status">Loading profile…</p>}
                    {saveError && <p role="alert">{saveError}</p>}
                    {/* Profile Image Section */}
                    <div className="profile-image-section">
                        <div className="profile-image-container">
                            <div className="profile-image-wrapper">
                                {previewImage ? (
                                    <img
                                        src={previewImage}
                                        alt="Profile"
                                        className="profile-image"
                                    />
                                ) : (
                                    <div className="profile-image-placeholder">
                                        <User size={80} />
                                    </div>
                                )}
                            </div>
                            <div className="photo-buttons-container">
                                <button
                                    type="button"
                                    className="upload-photo-btn"
                                    onClick={() => fileInputRef.current?.click()}
                                    disabled={!profile || isLoading}
                                    title="Upload new photo"
                                >
                                    <Camera size={20} />
                                    Upload new photo
                                </button>
                                {/* Show delete button when there's any image (preview, current, or user profile image) */}
                                {(photoChange !== null && (previewImage || profile?.photo_url)) && (
                                    <button
                                        type="button"
                                        className="delete-photo-btn"
                                        onClick={() => setPhotoChange(null)}
                                        disabled={!profile || isLoading}
                                        title="Delete photo"
                                    >
                                        <Trash2 size={20} />
                                        Delete photo
                                    </button>
                                )}
                            </div>
                            <input
                                ref={fileInputRef}
                                type="file"
                                accept="image/jpeg,image/png,image/webp"
                                onChange={handleImageChange}
                                style={{ display: 'none' }}
                            />
                        </div>
                    </div>

                    {/* Personal Information */}
                    <div className="form-section">
                        <h3 className="section-title">Personal Information</h3>

                        <div className="form-row">
                            <div className="form-group">
                                <label htmlFor="firstName">
                                    First Name *
                                </label>
                                <input
                                    type="text"
                                    id="firstName"
                                    name="firstName"
                                    value={profileData.firstName}
                                    onChange={handleInputChange}
                                    maxLength={150}
                                    placeholder="Enter your first name"
                                />
                            </div>

                            <div className="form-group">
                                <label htmlFor="lastName">
                                    Last Name *
                                </label>
                                <input
                                    type="text"
                                    id="lastName"
                                    name="lastName"
                                    value={profileData.lastName}
                                    onChange={handleInputChange}
                                    maxLength={150}
                                    placeholder="Enter your last name"
                                />
                            </div>
                        </div>

                        <div className="form-group">
                            <label htmlFor="email">
                                Email
                            </label>
                            <input
                                type="email"
                                id="email"
                                name="email"
                                value={profile?.email ?? ''}
                                readOnly
                                className="readonly-input"
                                placeholder="your.email@example.com"
                            />
                        </div>

                        <div className="form-group">
                            <label htmlFor="studentId">
                                <GraduationCap size={16} />
                                Student ID
                            </label>
                            <input
                                type="text"
                                id="studentId"
                                name="studentId"
                                value={profileData.studentId}
                                onChange={handleInputChange}
                                placeholder="Enter your student ID"
                            />
                        </div>
                    </div>

                    {/* Academic Information */}
                    <div className="form-section">
                        <h3 className="section-title">
                            <BookOpen size={18} />
                            Academic Information
                        </h3>

                        <div className="form-group">
                            <label htmlFor="university">
                                <MapPin size={16} />
                                University
                            </label>
                            <select
                                id="university"
                                name="university"
                                value={profileData.university}
                                onChange={handleInputChange}
                            >
                                <option value="">Select University</option>
                                <option value="Damascus University">Damascus University</option>
                                <option value="Aleppo Abdulaziz University">Aleppo University</option>
                                <option value="Syrian private University">Syrian private University </option>
                                <option value="Homs University">Homs University</option>
                                <option value="Hama University">Hama University</option>
                                <option value="IUST University">IUST University</option>
                                <option value="AIU University">AIU University</option>
                                <option value="Other">Other</option>
                            </select>
                        </div>

                        <div className="form-row">
                            <div className="form-group">
                                <label htmlFor="major">
                                    <BookOpen size={16} />
                                    Major
                                </label>
                                <select
                                    id="major"
                                    name="major"
                                    value={profileData.major}
                                    onChange={handleInputChange}
                                >
                                    <option value="">Select Major</option>
                                    <option value="Computer Science">Computer Science</option>
                                    <option value="Information Technology">Information Technology</option>
                                    <option value="Software Engineering">Software Engineering</option>
                                    <option value="Computer Engineering">Computer Engineering</option>
                                    <option value="Information Systems">Information Systems</option>
                                    <option value="Cybersecurity">Cybersecurity</option>
                                    <option value="Data Science">Data Science</option>
                                    <option value="Artificial Intelligence">Artificial Intelligence</option>
                                    <option value="Other">Other</option>
                                </select>
                            </div>

                            <div className="form-group">
                                <label htmlFor="academicYear">
                                    <Calendar size={16} />
                                    Academic Year
                                </label>
                                <select
                                    id="academicYear"
                                    name="academicYear"
                                    value={profileData.academicYear}
                                    onChange={handleInputChange}
                                >
                                    <option value="">Select Year</option>
                                    <option value="First Year">First Year</option>
                                    <option value="Second Year">Second Year</option>
                                    <option value="Third Year">Third Year</option>
                                    <option value="Fourth Year">Fourth Year</option>
                                    <option value="Fifth Year">Fifth Year</option>
                                    <option value="Graduate Student">Graduate Student</option>
                                </select>
                            </div>
                        </div>
                    </div>

                    {/* Action Buttons */}
                    <div className="profile-modal-actions">
                        <button
                            type="button"
                            className="btn-secondary"
                            onClick={close}
                            disabled={isLoading}
                        >
                            Cancel
                        </button>
                        <button
                            type="submit"
                            className="btn-primary"
                            disabled={!profile || isLoading}
                        >
                            {isLoading ? (
                                <>
                                    <div className="loading-spinner-small"></div>
                                    Saving...
                                </>
                            ) : (
                                <>
                                    <Save size={16} />
                                    Save Changes
                                </>
                            )}
                        </button>
                    </div>
                </form>
            </div>
        </div>
    );
};

export default ProfileModal;
