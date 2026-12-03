import { apiGet } from "./http";
import type { Course, KnowledgePoint } from "@/types/api";
import { appPath } from '@/appPath';

export function getCourses() {
  return apiGet<Course[]>("/courses");
}

export function getKnowledgePoints(courseId: number) {
  return apiGet<KnowledgePoint[]>(`/courses/${courseId}/knowledge-points`);
}

export function requestedCourseId() {
  const value = new URLSearchParams(window.location.search).get('course');
  const id = Number(value);
  return Number.isSafeInteger(id) && id > 0 ? id : null;
}

export function learningCourses(courses: Course[]) {
  return courses.filter((course) => !isPdfCourse(course) || course.status === 'active');
}

export function isPdfCourse(course?: Course) {
  return course?.visibility === 'class' || course?.visibility === 'personal';
}

export function coursePath(path: string, id: number | null) {
  return appPath(id ? `${path}?course=${id}` : path);
}
