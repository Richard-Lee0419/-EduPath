package com.edupath.course;

import com.edupath.common.ApiResponse;
import com.edupath.course.TeachingCourseService.Activation;
import com.edupath.course.TeachingCourseService.CourseFields;
import com.edupath.course.TeachingCourseService.TeachingCourse;
import jakarta.validation.Valid;
import java.util.List;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/personal-courses")
public class PersonalCourseController {
    private final TeachingCourseService courses;

    public PersonalCourseController(TeachingCourseService courses) {
        this.courses = courses;
    }

    @GetMapping
    public ApiResponse<List<TeachingCourse>> list() {
        return ApiResponse.success(courses.listPersonal());
    }

    @PostMapping
    public ApiResponse<TeachingCourse> create(@RequestBody CourseFields body) {
        return ApiResponse.success(courses.createPersonal(body));
    }

    @PatchMapping("/{id}")
    public ApiResponse<TeachingCourse> update(@PathVariable long id, @RequestBody CourseFields body) {
        return ApiResponse.success(courses.updatePersonal(id, body));
    }

    @PutMapping("/{id}/activation")
    public ApiResponse<TeachingCourse> activate(@PathVariable long id, @Valid @RequestBody Activation body) {
        return ApiResponse.success(courses.activatePersonal(id, body));
    }
}
