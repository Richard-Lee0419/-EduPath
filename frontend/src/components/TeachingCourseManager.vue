<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import CoursePdfPreview from './CoursePdfPreview.vue';
import { appPath } from '@/appPath';
import { loadReviewSample, reviewSampleName } from '@/api/reviewSample';
import {
  addTeachingClassStudent, createTeachingClass, listTeachingClasses, listTeachingClassMembers, type ClassMember,
  type ReviewStudent,
} from '@/api/classInsight';
import {
  deleteKnowledgeDocument, listKnowledgeDocuments, reindexKnowledgeDocument, uploadKnowledgeDocument,
  type KnowledgeDocument,
} from '@/api/kb';
import { normalizeTaskId, waitForAgentTask } from '@/api/task';
import {
  createTeachingCourse, listTeachingCourses, setTeachingCoursePublication, updateTeachingCourse, type TeachingCourse,
} from '@/api/teachingCourse';
import type { TeachingClass } from '@/types/api';

const props = defineProps<{ reviewDemo?: boolean; reviewStudents?: ReviewStudent[] }>();
const courses = ref<TeachingCourse[]>([]);
const classes = ref<TeachingClass[]>([]);
const newClassName = ref('');
const memberClassId = ref(0);
const studentUsername = ref('');
const members = ref<ClassMember[]>([]);
const memberName = (username: string) =>
  props.reviewStudents?.find((student) => student.username === username)?.display_name ?? username;
const availableStudents = computed(() =>
  props.reviewStudents?.filter((student) => !members.value.some((member) => member.user_id === student.user_id)) ?? []);
const documents = ref<KnowledgeDocument[]>([]);
const selectedId = ref(0);
const name = ref('');
const description = ref('');
const topics = ref('');
const allowCourseModel = ref(false);
const classIds = ref<number[]>([]);
const uploadTopic = ref<number | undefined>();
const fileInput = ref<HTMLInputElement | null>(null);
const pendingFiles = ref<File[]>([]);
const uploadProgress = ref('');
const preview = ref<InstanceType<typeof CoursePdfPreview> | null>(null);
const selected = computed(() => courses.value.find((course) => course.id === selectedId.value));
const busy = ref(false);
const message = ref('');
const error = ref('');
const fileMessages = ref<Array<{ filename: string; detail: string; passed: boolean }>>([]);
const statusLabels = { draft: '草稿', active: '已发布', archived: '已撤回' };
const indexLabels: Record<string, string> = { indexed: '可学习', failed: '解析或索引失败', pending: '待索引' };
const indexedCount = computed(() => documents.value.filter((document) => document.index_status === 'indexed').length);
const hasIndexedPdf = computed(() => indexedCount.value > 0);
const memberNames = computed(() =>
  members.value.filter((member) => member.class_role === 'student').map((member) => memberName(member.username)));
const isSampleCourse = computed(() => props.reviewDemo && selected.value?.code.startsWith('REVIEW-'));
const emit = defineEmits<{ classUpdated: [] }>();

async function operate(work: () => Promise<void>) {
  if (busy.value) return;
  busy.value = true;
  error.value = '';
  message.value = '';
  try {
    await work();
  } catch (failure) {
    error.value = failure instanceof Error ? failure.message : '课程操作失败，请重试';
  } finally {
    busy.value = false;
  }
}

async function loadDocuments(courseId: number) {
  documents.value = await listKnowledgeDocuments({ courseId });
}

function editCourse(course?: TeachingCourse) {
  selectedId.value = course?.id ?? 0;
  name.value = course?.name ?? '';
  description.value = course?.description ?? '';
  topics.value = course?.topics.map((topic) => topic.name).join('\n') ?? '';
  allowCourseModel.value = course?.course_model_allowed ?? false;
  classIds.value = [...(course?.class_ids ?? [])];
  uploadTopic.value = undefined;
  if (fileInput.value) fileInput.value.value = '';
  pendingFiles.value = [];
  fileMessages.value = [];
}

function selectCourse(id: number) {
  return operate(async () => {
    const course = courses.value.find((item) => item.id === id);
    editCourse(course);
    documents.value = [];
    if (course) await loadDocuments(course.id);
  });
}

function upsert(course: TeachingCourse) {
  const exists = courses.value.some((item) => item.id === course.id);
  courses.value = exists ? courses.value.map((item) => item.id === course.id ? course : item) : [...courses.value, course];
}

function save() {
  return operate(async () => {
    const current = selected.value;
    const topicNames = topics.value.split(/\r?\n/).map((topic) => topic.trim()).filter(Boolean);
    if (!name.value.trim() || !topicNames.length || topicNames.length > 30) throw new Error('请输入课程名称和 1–30 个知识点');
    if (topicNames.some((topic) => topic.length > 100)) throw new Error('每个知识点不能超过 100 字');
    if (new Set(topicNames.map((topic) => topic.toLowerCase())).size !== topicNames.length) throw new Error('知识点名称不能重复');
    const changedTopics = topicNames.join('\n') !== current?.topics.map((topic) => topic.name).join('\n');
    const draft = { name: name.value.trim(), description: description.value.trim(), course_model_allowed: allowCourseModel.value, ...(changedTopics ? { topics: topicNames } : {}) };
    const course = current ? await updateTeachingCourse(current.id, draft) : await createTeachingCourse(draft);
    upsert(course);
    editCourse(course);
    await loadDocuments(course.id);
    message.value = current ? '课程信息已保存。' : '已创建课程草稿，可以上传讲义。';
  });
}

async function setPublication(courseId: number, published: boolean) {
  const course = await setTeachingCoursePublication(courseId, classIds.value, published);
  upsert(course);
  classIds.value = [...course.class_ids];
  message.value = published ? '课程已向选中的班级发布。' : '课程已撤回，班内学生暂时无法访问。';
  emit('classUpdated');
}

function publish(published: boolean) {
  const course = selected.value;
  if (course) return operate(() => setPublication(course.id, published));
}

function publishSample() {
  const course = selected.value;
  if (!isSampleCourse.value || !course || !classIds.value.length) return;
  return operate(async () => {
    const sample = documents.value.find((document) => document.filename === reviewSampleName);
    if (sample?.index_status !== 'indexed') {
      if (sample) {
        const created = await reindexKnowledgeDocument(sample.id);
        try {
          await waitForAgentTask(normalizeTaskId(created));
        } finally {
          await loadDocuments(course.id);
        }
      } else {
        const result = await uploadKnowledgeDocument(course.id, await loadReviewSample());
        await loadDocuments(course.id);
        if (result.index_status !== 'indexed') throw new Error(result.index_error || '示例 PDF 未完成索引');
      }
    }
    await setPublication(course.id, true);
  });
}

function createClass() {
  return operate(async () => {
    const label = newClassName.value.trim();
    if (!label) throw new Error('请输入班级名称');
    const result = await createTeachingClass(label);
    classes.value = await listTeachingClasses();
    memberClassId.value = result.class_info.id;
    members.value = [];
    studentUsername.value = '';
    newClassName.value = '';
    message.value = `班级「${result.class_info.name}」已创建。`;
    emit('classUpdated');
  });
}

function chooseMemberClass() {
  members.value = [];
  studentUsername.value = '';
  if (!memberClassId.value) return;
  return operate(async () => { members.value = await listTeachingClassMembers(memberClassId.value); });
}

function addStudent() {
  return operate(async () => {
    const username = studentUsername.value.trim();
    if (!memberClassId.value || !username) throw new Error('请先选择班级并输入学生用户名');
    members.value = await addTeachingClassStudent(memberClassId.value, username);
    studentUsername.value = '';
    message.value = `学生「${memberName(username)}」已加入班级。`;
    emit('classUpdated');
  });
}

function chooseFiles(event: Event) {
  pendingFiles.value = Array.from((event.target as HTMLInputElement).files ?? []);
  fileMessages.value = [];
}

function upload() {
  const input = fileInput.value;
  const files = pendingFiles.value;
  const courseId = selectedId.value;
  if (!courseId || !files.length || !input) return;
  return operate(async () => {
    fileMessages.value = [];
    for (const [index, file] of files.entries()) {
      uploadProgress.value = `正在处理 ${index + 1}/${files.length} · ${file.name}`;
      try {
        if (!/\.pdf$/i.test(file.name) || file.size > 8 * 1024 * 1024) {
          throw new Error('请选择 8 MiB 以内的 PDF');
        }
        const result = await uploadKnowledgeDocument(courseId, file, uploadTopic.value);
        const passed = result.index_status === 'indexed';
        const detail = passed ? '已索引，可用于学习' : result.index_error || '解析或索引失败';
        fileMessages.value.push({ filename: file.name, detail, passed });
      } catch (failure) {
        fileMessages.value.push({ filename: file.name, detail: failure instanceof Error ? failure.message : '上传失败', passed: false });
      }
    }
    input.value = '';
    pendingFiles.value = [];
    uploadProgress.value = '';
    await loadDocuments(courseId);
  });
}

function reindex(document: KnowledgeDocument) {
  return operate(async () => {
    const created = await reindexKnowledgeDocument(document.id);
    try {
      await waitForAgentTask(normalizeTaskId(created));
      message.value = '资料已完成索引。';
    } finally {
      await loadDocuments(selectedId.value);
    }
  });
}

function remove(document: KnowledgeDocument) {
  if (!window.confirm(`删除「${document.filename}」？学生将无法继续访问这份资料。`)) return;
  return operate(async () => {
    await deleteKnowledgeDocument(document.id);
    await loadDocuments(selectedId.value);
    message.value = '资料已删除。';
  });
}

onMounted(() => operate(async () => {
  [courses.value, classes.value] = await Promise.all([listTeachingCourses(), listTeachingClasses()]);
  const course = (props.reviewDemo && courses.value.find((item) => item.code.startsWith('REVIEW-'))) || courses.value[0];
  editCourse(course);
  if (props.reviewDemo) {
    memberClassId.value = course?.class_ids[0] ?? classes.value[0]?.id ?? 0;
    if (memberClassId.value) members.value = await listTeachingClassMembers(memberClassId.value);
  }
  if (course) await loadDocuments(course.id);
}));
</script>

<template>
  <section id="teaching-courses" class="teaching-courses" aria-labelledby="teaching-course-title">
    <header class="course-toolbar">
      <div>
        <h2 id="teaching-course-title">班级课程管理</h2>
        <p>上传课程讲义，建立资料索引，再发布给指定班级。</p>
      </div>
      <div class="course-toolbar-actions">
        <label class="course-field course-switch">
          <span>管理课程</span>
          <select :value="selectedId" :disabled="busy" @change="selectCourse(Number(($event.target as HTMLSelectElement).value))">
            <option :value="0">新建班级课程</option>
            <option v-for="course in courses" :key="course.id" :value="course.id">{{ course.name }} · {{ statusLabels[course.status] }}</option>
          </select>
        </label>
        <button v-if="selected" class="course-button" type="button" :disabled="busy" @click="selectCourse(0)">新建课程</button>
      </div>
    </header>

    <p v-if="error" class="course-feedback is-error" role="alert">{{ error }}</p>
    <p v-if="message" class="course-feedback" role="status">{{ message }}</p>
    <section v-if="isSampleCourse" class="review-course" aria-label="示例课程体验">
      <div>
        <h3>{{ selected?.name }}</h3>
        <p v-if="selected?.status === 'active'">讲义已发布。点击「切换体验身份」，在学生端打开同一门课。</p>
        <p v-else>导入两页示例讲义后，可在学生端按讲义提问并查看引用页。</p>
      </div>
      <button v-if="selected?.status !== 'active'" class="course-button primary" type="button" :disabled="busy || !classIds.length" @click="publishSample">
        导入示例 PDF 并发布
      </button>
    </section>

    <div class="course-workspace">
      <form class="course-panel course-settings" @submit.prevent="save">
        <div class="course-panel-heading">
          <h3>{{ selected ? '编辑课程' : '创建课程' }}</h3>
          <span v-if="selected" class="course-pill" :data-state="selected.status">{{ statusLabels[selected.status] }}</span>
        </div>
        <label class="course-field">课程名称<input v-model="name" placeholder="例如：计算机组成原理实验" required maxlength="100" :disabled="busy" /></label>
        <label class="course-field">课程介绍<textarea v-model="description" placeholder="这门课程会学到什么？" rows="2" maxlength="4000" :disabled="busy" /></label>
        <label class="course-field">知识点（每行一项）<textarea v-model="topics" placeholder="例如：Cache 地址拆分" rows="4" required :disabled="busy" /></label>
        <label class="class-option"><input v-model="allowCourseModel" type="checkbox" :disabled="busy" /> <span>允许网站 AI 读取本课程的相关讲义摘录，用于生成学习资源和测验</span></label>
        <button class="course-button" :class="{ primary: !selected }" type="submit" :disabled="busy">{{ selected ? '保存课程信息' : '创建课程草稿' }}</button>
      </form>

      <section v-if="selected" class="course-panel course-library" aria-label="PDF 课程资料管理">
        <div class="course-panel-heading">
          <div>
            <h3>PDF 课程资料</h3>
            <p>已索引的资料可用于课程检索、带页码答疑和学习资源生成。</p>
          </div>
          <span class="course-pill" :data-state="hasIndexedPdf ? 'indexed' : 'pending'">{{ indexedCount }}/{{ documents.length }} 份已索引</span>
        </div>
        <form class="course-upload" @submit.prevent="upload">
          <label class="file-picker">
            <svg aria-hidden="true" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.5">
              <path d="M12 16V4m-4 4 4-4 4 4M5 15v4a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-4" stroke-linecap="round" stroke-linejoin="round" />
            </svg>
            <span><strong>选择 PDF（可多选）</strong><small>每份最多 8 MiB、100 页，需为可提取正文的未加密 PDF。</small></span>
            <input ref="fileInput" aria-label="选择 PDF（可多选）" type="file" multiple accept=".pdf,application/pdf" :disabled="busy" @change="chooseFiles" />
          </label>
          <ul v-if="pendingFiles.length" class="chosen-files" aria-label="待上传资料">
            <li v-for="(file, idx) in pendingFiles" :key="idx">{{ file.name }}</li>
          </ul>
          <div class="upload-controls">
            <label class="course-field">关联知识点
              <select v-model="uploadTopic" :disabled="busy">
                <option :value="undefined">整门课程</option>
                <option v-for="topic in selected.topics" :key="topic.id" :value="topic.id">{{ topic.name }}</option>
              </select>
            </label>
            <button class="course-button primary" type="submit" :disabled="busy || !pendingFiles.length">上传课程 PDF</button>
          </div>
          <p v-if="uploadProgress" class="upload-progress" aria-live="polite">{{ uploadProgress }}</p>
        </form>
        <ul v-if="fileMessages.length" class="file-results" aria-live="polite">
          <li v-for="(entry, idx) in fileMessages" :key="idx" :class="{ 'is-error': !entry.passed }">
            <strong>{{ entry.filename }}</strong> · {{ entry.detail }}
          </li>
        </ul>
        <p v-if="!documents.length && !busy" class="course-empty">上传第一份讲义后，即可在这里预览原文和跟踪索引状态。</p>
        <ul v-else-if="documents.length" class="course-documents">
          <li v-for="document in documents" :key="document.id">
            <svg class="document-icon" aria-hidden="true" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.5">
              <path d="M13 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V9l-6-6Zm0 0v6h6M8 13h8m-8 4h6" stroke-linecap="round" stroke-linejoin="round" />
            </svg>
            <div class="document-info">
              <strong>{{ document.filename }}</strong>
              <div class="document-tags">
                <span class="course-pill" :data-state="document.index_status">{{ indexLabels[document.index_status] || document.index_status }}</span>
                <small>{{ selected.topics.find((topic) => topic.id === document.knowledge_point_id)?.name || '整门课程' }}</small>
              </div>
              <p v-if="document.index_error" class="is-error">{{ document.index_error }}</p>
            </div>
            <div class="course-actions document-actions">
              <button v-if="document.index_status === 'indexed'" class="course-link" type="button" @click="preview?.open(document.id, 1, document.filename)">查看原文</button>
              <button class="course-link" type="button" :disabled="busy" @click="reindex(document)">重建索引</button>
              <button class="course-link is-danger" type="button" :disabled="busy" @click="remove(document)">删除</button>
            </div>
          </li>
        </ul>
      </section>
      <section v-else class="course-panel course-empty-library" aria-label="PDF 课程资料管理">
        <h3>PDF 课程资料</h3>
        <p>创建草稿后，可以一次上传多份讲义。索引就绪的资料可作为学生辅导、练习与资源生成的依据。</p>
      </section>
    </div>

    <section v-if="selected" class="course-panel course-publication" aria-label="发布给班级">
      <div class="course-panel-heading">
        <div>
          <h3>发布给班级</h3>
          <p v-if="!classes.length">先在下方「班级与成员」创建班级。</p>
          <p v-else>勾选可访问本课程的班级。</p>
        </div>
      </div>
      <div v-if="classes.length" class="course-actions">
        <label v-for="group in classes" :key="group.id" class="class-option">
          <input v-model="classIds" type="checkbox" :value="group.id" :disabled="busy" />
          <span>{{ group.name }}</span>
        </label>
      </div>
      <small v-if="!hasIndexedPdf">成功索引至少一份 PDF 后，即可发布。</small>
      <div class="course-actions">
        <button class="course-button primary" type="button" :disabled="busy || !classIds.length || !hasIndexedPdf" @click="publish(true)">
          {{ selected.status === 'active' ? '更新发布班级' : '发布课程' }}
        </button>
        <a v-if="selected.status === 'active'" class="course-button" :href="appPath(`/knowledge-base?course=${selected.id}`)">打开课程知识库</a>
        <button v-if="selected.status === 'active'" class="course-link is-danger" type="button" :disabled="busy" @click="publish(false)">撤回课程</button>
      </div>
    </section>

    <details class="classroom-controls" :open="reviewDemo">
      <summary><strong>班级与成员</strong><span>{{ classes.length }} 个班级</span></summary>
      <div class="classroom-forms">
        <form class="course-panel" @submit.prevent="createClass">
          <label class="course-field">班级名称<input v-model="newClassName" placeholder="例如：计科 2401 班" required maxlength="255" :disabled="busy" /></label>
          <button class="course-button" type="submit" :disabled="busy">创建班级</button>
        </form>
        <form v-if="classes.length" class="course-panel" @submit.prevent="addStudent">
          <label class="course-field">添加到班级
            <select v-model.number="memberClassId" :disabled="busy" @change="chooseMemberClass">
              <option :value="0" disabled>选择班级</option>
              <option v-for="group in classes" :key="group.id" :value="group.id">{{ group.name }}</option>
            </select>
          </label>
          <label v-if="reviewDemo" class="course-field">选择示例学生
            <select v-model="studentUsername" required :disabled="busy || !availableStudents.length">
              <option value="" disabled>{{ availableStudents.length ? '请选择要添加的学生' : '示例学生已全部入班' }}</option>
              <option v-for="student in availableStudents" :key="student.user_id" :value="student.username">{{ student.display_name }}</option>
            </select>
          </label>
          <label v-else class="course-field">学生用户名<input v-model="studentUsername" placeholder="填写学生注册时的用户名" required maxlength="255" :disabled="busy" /></label>
          <button class="course-button" type="submit" :disabled="busy || !memberClassId || (reviewDemo && !studentUsername)">添加学生</button>
          <small v-if="memberClassId && memberNames.length">班级学生：{{ memberNames.join('、') }}</small>
        </form>
      </div>
    </details>
    <CoursePdfPreview ref="preview" />
  </section>
</template>

<style scoped>
.teaching-courses {
  --course-ink: #173f37;
  --course-muted: #526c64;
  --course-accent: #087766;
  --course-border: #dcebe4;
  display: grid;
  gap: 16px;
  padding: clamp(18px, 3vw, 30px);
  scroll-margin-top: 88px;
  border: 1px solid var(--course-border);
  border-radius: 26px;
  background: rgba(255, 255, 255, .82);
  box-shadow: 0 14px 45px rgba(30, 77, 66, .06);
  color: var(--course-ink);
}
.course-toolbar, .course-toolbar-actions, .course-panel-heading, .review-course, .course-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
}
.course-toolbar, .course-panel-heading, .review-course { justify-content: space-between; }
.course-toolbar-actions { align-items: end; }
.course-toolbar h2 { margin: 0; font-size: clamp(22px, 3vw, 30px); letter-spacing: -.04em; }
.teaching-courses h3, .teaching-courses p { margin: 0; }
.teaching-courses h3 { font-size: 18px; letter-spacing: -.02em; }
.course-toolbar p, .course-panel-heading p, .review-course p { margin-top: 4px; }
.teaching-courses p, .teaching-courses small { color: var(--course-muted); line-height: 1.55; }
.teaching-courses p { font-size: 14px; }
.teaching-courses small { font-size: 12px; overflow-wrap: anywhere; }
.course-workspace, .classroom-forms { display: grid; grid-template-columns: minmax(0, .8fr) minmax(0, 1.2fr); gap: 16px; align-items: start; }
.course-panel {
  display: grid;
  gap: 14px;
  align-content: start;
  min-width: 0;
  padding: clamp(15px, 2vw, 22px);
  border: 1px solid var(--course-border);
  border-radius: 18px;
  background: #fffefa;
}
.course-settings, .course-library { height: 100%; }
.course-library { background: #fff; }
.course-empty-library { min-height: 200px; align-content: center; background: #f5faf6; }
.course-publication, .review-course { background: #eef7f2; }
.review-course { padding: 15px 18px; border-radius: 15px; }
.course-field { display: grid; gap: 6px; color: var(--course-ink); font-size: 13px; font-weight: 700; min-width: 0; }
.course-switch { width: min(46vw, 220px); }
.course-field input, .course-field select, .course-field textarea {
  width: 100%;
  min-width: 0;
  min-height: 40px;
  padding: 9px 11px;
  border: 1px solid #cadad1;
  border-radius: 11px;
  background: #fff;
  color: var(--course-ink);
  font: inherit;
  font-weight: 500;
}
.course-field textarea { resize: vertical; line-height: 1.55; }
.course-field :is(input, select, textarea):focus-visible, .course-button:focus-visible, .course-link:focus-visible, summary:focus-visible {
  outline: 2px solid #148d78;
  outline-offset: 2px;
}
.course-button, .course-link { cursor: pointer; font: inherit; font-size: 13px; font-weight: 750; }
.course-button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  justify-self: start;
  min-height: 40px;
  padding: 8px 13px;
  border: 1px solid #cbded4;
  border-radius: 11px;
  color: #146050;
  background: #fff;
  text-decoration: none;
}
.course-button:not(:disabled):hover { background: #e9f5ee; }
.course-button.primary { border-color: #086657; background: #086657; color: #fff; }
.course-button.primary:not(:disabled):hover { background: #064d42; }
.course-button:disabled, .course-link:disabled { opacity: .5; cursor: default; }
.course-link { background: transparent; border: 0; padding: 5px 0; color: #116553; }
.course-link:not(:disabled):hover { text-decoration: underline; text-underline-offset: 3px; }
.course-link.is-danger, .teaching-courses .is-error { color: #a32d35; }
.course-pill {
  width: fit-content;
  padding: 4px 8px;
  border-radius: 999px;
  background: #e7efeb;
  color: #425e54;
  font-size: 11px;
  font-weight: 800;
  white-space: nowrap;
}
.course-pill[data-state="indexed"], .course-pill[data-state="active"] { color: #116553; background: #e0f3e9; }
.course-pill[data-state="draft"], .course-pill[data-state="pending"] { color: #785018; background: #f8efda; }
.course-pill[data-state="failed"] { color: #a32d35; background: #fbeceb; }
.course-upload { display: grid; gap: 10px; }
.file-picker {
  position: relative;
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 15px;
  border: 1px dashed #8dbfae;
  border-radius: 13px;
  background: #f2f9f4;
  color: #116553;
}
.file-picker:hover, .file-picker:focus-within { border-color: #087766; background: #eaf6ef; }
.file-picker:focus-within { outline: 2px solid #148d78; outline-offset: 2px; }
.file-picker input { position: absolute; inset: 0; width: 100%; height: 100%; opacity: 0; cursor: pointer; }
.file-picker input:disabled { cursor: default; }
.file-picker svg { flex: 0 0 22px; width: 22px; }
.file-picker span { display: grid; gap: 2px; font-size: 14px; }
.upload-controls { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: end; gap: 10px; }
.chosen-files, .course-documents, .file-results { margin: 0; padding: 0; list-style: none; overflow-wrap: anywhere; }
.chosen-files { display: flex; flex-wrap: wrap; gap: 6px; }
.chosen-files li { padding: 4px 8px; border-radius: 7px; background: #edf4ee; color: var(--course-muted); font-size: 12px; }
.file-results, .course-empty, .upload-progress, .course-feedback { padding: 10px 12px; border-radius: 10px; background: #f2f8f3; font-size: 13px; }
.course-feedback.is-error { background: #fff0ee; }
.course-documents li { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; align-items: center; gap: 10px; padding: 11px 0; border-top: 1px solid #e5eee7; }
.document-icon { width: 24px; padding: 3px; color: #167765; background: #edf7f0; border-radius: 6px; }
.document-info { min-width: 0; font-size: 14px; }
.document-tags { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin-top: 4px; }
.document-actions { gap: 9px; }
.class-option { display: flex; align-items: center; gap: 8px; max-width: 100%; padding: 8px 11px; border: 1px solid #d4e6db; border-radius: 10px; background: #fbfffc; font-size: 13px; cursor: pointer; }
.class-option input[type="checkbox"] { flex: 0 0 16px; width: 16px; height: 16px; margin: 0; accent-color: #087766; }
.class-option span { overflow-wrap: anywhere; }
.classroom-controls { border-top: 1px solid var(--course-border); padding-top: 12px; }
.classroom-controls summary { padding: 7px 0; cursor: pointer; font-weight: 800; }
.classroom-controls summary span { margin-left: 8px; color: var(--course-muted); font-size: 12px; font-weight: 600; }
.classroom-forms { margin: 10px 0 0; }

@media (max-width: 800px) {
  .course-workspace, .classroom-forms { grid-template-columns: minmax(0, 1fr); }
  .course-settings, .course-library { height: auto; }
}
@media (max-width: 520px) {
  .course-toolbar-actions { width: 100%; }
  .course-switch { flex: 1; width: auto; }
  .upload-controls { grid-template-columns: minmax(0, 1fr); }
  .course-documents li { grid-template-columns: auto minmax(0, 1fr); }
  .document-actions { grid-column: 2; }
}
</style>
