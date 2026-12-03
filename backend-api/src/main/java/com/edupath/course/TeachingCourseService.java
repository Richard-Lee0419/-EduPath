package com.edupath.course;

import com.edupath.auth.AuthContext;
import com.edupath.auth.RoleGuard;
import com.edupath.auth.UserRepository;
import com.edupath.kb.KnowledgeDocumentRepository;
import jakarta.validation.constraints.NotNull;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.UUID;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

@Service
public class TeachingCourseService {

    private final CourseRepository courses;
    private final ClassRepository classes;
    private final UserRepository users;
    private final RoleGuard roles;
    private final KnowledgeDocumentRepository documents;
    private final CourseAccess access;

    TeachingCourseService(CourseRepository courses, ClassRepository classes, UserRepository users, RoleGuard roles,
                          KnowledgeDocumentRepository documents, CourseAccess access) {
        this.courses = courses;
        this.classes = classes;
        this.users = users;
        this.roles = roles;
        this.documents = documents;
        this.access = access;
    }

    List<TeachingCourse> list() {
        roles.requireAny("teacher", "admin");
        return courses.listCourses().stream().filter(course -> "class".equals(course.visibility()))
                .filter(course -> access.canManage(course.id()))
                .map(this::toTeachingCourse).toList();
    }

    @Transactional
    public TeachingCourse create(CourseFields request) {
        roles.requireAny("teacher", "admin");
        return createDraft(request, "class");
    }

    public List<TeachingCourse> listPersonal() {
        roles.requireAny("student");
        return courses.listPersonalCourses(AuthContext.requirePrincipal().userId()).stream()
                .map(this::toTeachingCourse).toList();
    }

    @Transactional
    public TeachingCourse createPersonal(CourseFields request) {
        roles.requireAny("student");
        return createDraft(request, "personal");
    }

    private TeachingCourse createDraft(CourseFields request, String visibility) {
        long userId = AuthContext.requirePrincipal().userId();
        String name = name(request.name(), "课程名称", 100);
        String description = description(request.description());
        List<String> topics = topics(request.topics());
        long id = courses.createCourse(visibility.toUpperCase(Locale.ROOT) + "-" + UUID.randomUUID(), name,
                description, userId, visibility, "draft");
        if ("class".equals(visibility)) users.grantCourseManager(userId, id);
        if (Boolean.TRUE.equals(request.courseModelAllowed())) courses.setCourseModelAllowed(id, true);
        for (int i = 0; i < topics.size(); i++) {
            courses.createKnowledgePoint(id, null, topics.get(i), "basic", i);
        }
        return read(id);
    }

    @Transactional
    public TeachingCourse update(long id, CourseFields request) {
        roles.requireAny("teacher", "admin");
        lockManagedCourse(id, "class");
        return updateDraft(id, request);
    }

    @Transactional
    public TeachingCourse updatePersonal(long id, CourseFields request) {
        roles.requireAny("student");
        lockManagedCourse(id, "personal");
        return updateDraft(id, request);
    }

    private TeachingCourse updateDraft(long id, CourseFields request) {
        String name = request.name() == null ? null : name(request.name(), "课程名称", 100);
        courses.updateCourse(id, name, description(request.description()), null);
        if (request.courseModelAllowed() != null) courses.setCourseModelAllowed(id, request.courseModelAllowed());
        if (request.topics() != null) {
            List<String> desired = topics(request.topics());
            List<CourseRepository.KnowledgePointRow> current = courses.listKnowledgePoints(id);
            for (CourseRepository.KnowledgePointRow point : current) {
                if (desired.contains(point.name())) continue;
                if (documents.hasTopicDocuments(id, point.id())) {
                    throw new ResponseStatusException(HttpStatus.CONFLICT,
                            "知识点「" + point.name() + "」仍有资料，请先处理对应 PDF");
                }
                courses.updateKnowledgePoint(point.id(), null, null, "deleted");
            }
            for (int i = 0; i < desired.size(); i++) {
                String item = desired.get(i);
                var existing = current.stream().filter(point -> point.name().equals(item)).findFirst();
                if (existing.isPresent()) courses.orderKnowledgePoint(existing.get().id(), i);
                else courses.createKnowledgePoint(id, null, item, "basic", i);
            }
        }
        return read(id);
    }

    @Transactional
    public TeachingCourse publish(long id, Publication request) {
        roles.requireAny("teacher", "admin");
        CourseRepository.CourseRow course = lockManagedCourse(id, "class");
        List<Long> ids = request.classIds() == null ? classes.courseClassIds(id) : request.classIds();
        if (ids.stream().anyMatch(classId -> classId == null || classId < 1)) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "班级编号无效");
        }
        List<Long> selected = ids.stream().distinct().toList();
        var user = AuthContext.requirePrincipal();
        for (long classId : selected) {
            ClassRepository.ClassRow classroom = classes.find(classId);
            if (classroom == null || !"active".equals(classroom.status())
                    || (!"admin".equals(user.role()) && classroom.ownerUserId() != user.userId())) {
                throw new ResponseStatusException(HttpStatus.FORBIDDEN, "只能选择自己负责的有效班级");
            }
        }
        if (request.published()) {
            if (selected.isEmpty()) throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "请至少选择一个班级");
            requireIndexedPdf(id);
        }
        classes.replaceCourseClasses(id, selected);
        String status = request.published() ? "active" : "draft".equals(course.status()) ? "draft" : "archived";
        courses.updateCourse(id, null, null, status);
        return read(id);
    }

    @Transactional
    public TeachingCourse activatePersonal(long id, Activation request) {
        roles.requireAny("student");
        CourseRepository.CourseRow course = lockManagedCourse(id, "personal");
        if (request.active()) requireIndexedPdf(id);
        String status = request.active() ? "active" : "draft".equals(course.status()) ? "draft" : "archived";
        courses.updateCourse(id, null, null, status);
        return read(id);
    }

    private void requireIndexedPdf(long id) {
        if (!documents.hasIndexedPdf(id)) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "请先上传至少一份成功入库的课程 PDF");
        }
    }

    private CourseRepository.CourseRow lockManagedCourse(long id, String visibility) {
        roles.requireCourseManager(id);
        return courses.lockPdfCourse(id).filter(course -> visibility.equals(course.visibility()))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "课程不存在或当前入口无法管理该课程"));
    }

    private TeachingCourse read(long id) {
        return courses.findCourse(id).map(this::toTeachingCourse).orElseThrow();
    }

    private TeachingCourse toTeachingCourse(CourseRepository.CourseRow course) {
        return new TeachingCourse(course.id(), course.code(), course.name(), course.description(), course.status(),
                "class".equals(course.visibility()) ? classes.courseClassIds(course.id()) : List.of(),
                access.courseModelAllowed(course.id()), courses.listKnowledgePoints(course.id()).stream()
                        .map(point -> new Topic(point.id(), point.name())).toList());
    }

    private static List<String> topics(List<String> names) {
        if (names == null || names.isEmpty() || names.size() > 30) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "请设置 1–30 个知识点");
        }
        List<String> result = new ArrayList<>();
        var seen = new HashSet<String>();
        for (String value : names) {
            String topic = name(value, "知识点名称", 100);
            if (!seen.add(topic.toLowerCase(Locale.ROOT))) {
                throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "知识点名称不能重复");
            }
            result.add(topic);
        }
        return result;
    }

    private static String name(String value, String label, int maxLength) {
        String text = value == null ? "" : value.strip();
        if (text.isEmpty() || text.length() > maxLength) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, label + "须为 1–" + maxLength + " 字");
        }
        return text;
    }

    private static String description(String value) {
        if (value == null) return null;
        String text = value.strip();
        if (text.length() > 4000) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "课程简介不能超过 4000 字");
        }
        return text;
    }

    public record CourseFields(String name, String description, List<String> topics, Boolean courseModelAllowed) {}

    public record Publication(List<Long> classIds, boolean published) {}

    public record Activation(@NotNull Boolean active) {}

    public record TeachingCourse(long id, String code, String name, String description, String status,
                                 List<Long> classIds, boolean courseModelAllowed, List<Topic> topics) {}

    public record Topic(long id, String name) {}
}
