import { apiGet, apiPatch, apiPost, request } from './http';
import type { Course } from '@/types/api';

export type PersonalCourse = Course & {
  status: 'draft' | 'active' | 'archived';
  course_model_allowed: boolean;
  topics: { id: number; name: string }[];
};

type CourseDraft = { name: string; description: string; topics?: string[]; course_model_allowed: boolean };
const collection = '/personal-courses';

export const listPersonalCourses = () => apiGet<PersonalCourse[]>(collection);
export const createPersonalCourse = (course: CourseDraft) => apiPost<PersonalCourse>(collection, course);
export const updatePersonalCourse = (id: number, course: CourseDraft) =>
  apiPatch<PersonalCourse>(`${collection}/${id}`, course);
export const setPersonalCourseActivation = (id: number, active: boolean) =>
  request<PersonalCourse>(`${collection}/${id}/activation`, {
    method: 'PUT',
    body: JSON.stringify({ active }),
  });
