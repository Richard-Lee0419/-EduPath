<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import { coursePath } from '@/api/course';
import { createPersonalCourse, listPersonalCourses, setPersonalCourseActivation, updatePersonalCourse, type PersonalCourse } from '@/api/personalCourse';
import { deleteKnowledgeDocument, listKnowledgeDocuments, reindexKnowledgeDocument, uploadKnowledgeDocument, type KnowledgeDocument } from '@/api/kb';
import { normalizeTaskId, waitForAgentTask } from '@/api/task';
import CoursePdfPreview from '@/components/CoursePdfPreview.vue';
import PersonalPdfTutor from '@/components/PersonalPdfTutor.vue';

const props = defineProps<{ reviewDemo?: boolean }>();

const courses = ref<PersonalCourse[]>([]);
const selectedId = ref<number | null>(null);
const selected = computed(() => courses.value.find((course) => course.id === selectedId.value));
const documents = ref<KnowledgeDocument[]>([]);
const documentsLoaded = ref(false);
const files = ref<File[]>([]);
const topicId = ref<number>();
const name = ref('');
const description = ref('');
const topics = ref('');
const allowCourseModel = ref(false);
const formOpen = ref(false);
const editing = ref(false);
const libraryLoaded = ref(false);
const busy = ref('');
const message = ref('');
const error = ref('');
const results = ref<{ filename: string; detail: string; passed: boolean }[]>([]);
const fileInput = ref<HTMLInputElement | null>(null);
const preview = ref<InstanceType<typeof CoursePdfPreview> | null>(null);
const indexedCount = computed(() => documents.value.filter((document) => document.index_status === 'indexed').length);
const statusLabels = { draft: '待启用', active: '学习中', archived: '已归档' };
const destinations = [
  { label: '智能辅导', path: '/tutor', caption: '跨讲义提问与查看引用页' },
  { label: '生成学习资源', path: '/resource-generate', caption: '用课程内容生成讲义和练习' },
  { label: '学习路径', path: '/learning-path', caption: '安排本课程的学习顺序' },
  { label: '课程测验', path: '/quiz', caption: '练习知识点并查看反馈' },
  { label: '学习评估', path: '/evaluation', caption: '回看课程测验与学习表现' },
];

async function run(status: string, action: () => Promise<void>) {
  if (busy.value) return;
  busy.value = status;
  error.value = '';
  message.value = '';
  try {
    await action();
  } catch (failure) {
    error.value = failure instanceof Error ? failure.message : '操作失败，请重试。';
  } finally {
    busy.value = '';
  }
}

function upsert(course: PersonalCourse) {
  courses.value = courses.value.some((item) => item.id === course.id)
    ? courses.value.map((item) => item.id === course.id ? course : item)
    : [course, ...courses.value];
}

async function loadDocs(courseId: number) {
  documentsLoaded.value = false;
  documents.value = await listKnowledgeDocuments({ courseId });
  documentsLoaded.value = true;
}

function clearPendingFiles() {
  files.value = [];
  results.value = [];
  topicId.value = undefined;
  if (fileInput.value) fileInput.value.value = '';
}

async function openCourse(id: number) {
  selectedId.value = id;
  formOpen.value = false;
  documents.value = [];
  clearPendingFiles();
  await loadDocs(id);
}

function selectCourse(id: number) {
  return run('正在读取课程资料…', () => openCourse(id));
}

function loadLibrary() {
  return run('正在读取个人课程…', async () => {
    courses.value = await listPersonalCourses();
    libraryLoaded.value = true;
    const first = courses.value.find((course) => course.status !== 'archived') ?? courses.value[0];
    if (first) await openCourse(first.id);
  });
}

function openForm(course?: PersonalCourse) {
  formOpen.value = true;
  editing.value = Boolean(course);
  name.value = course?.name ?? '';
  description.value = course?.description ?? '';
  topics.value = course?.topics.map((topic) => topic.name).join('\n') ?? '';
  allowCourseModel.value = course?.course_model_allowed ?? false;
}

function saveCourse() {
  return run(editing.value ? '正在保存课程…' : '正在创建课程…', async () => {
    const current = editing.value ? selected.value : undefined;
    const normalizedName = name.value.trim();
    const topicNames = topics.value.split(/\r?\n/).map((topic) => topic.trim()).filter(Boolean);
    if (!normalizedName) throw new Error('请输入课程名称。');
    if (!topicNames.length) topicNames.push(normalizedName);
    if (topicNames.length > 30 || topicNames.some((topic) => topic.length > 100)) {
      throw new Error('最多设置 30 个知识点，每个不超过 100 字。');
    }
    if (new Set(topicNames.map((topic) => topic.toLowerCase())).size !== topicNames.length) {
      throw new Error('请合并重复的知识点。');
    }
    const draft = { name: normalizedName, description: description.value.trim(), course_model_allowed: allowCourseModel.value, ...(current?.topics.map((topic) => topic.name).join('\n') === topicNames.join('\n') ? {} : { topics: topicNames }) };
    const course = current ? await updatePersonalCourse(current.id, draft) : await createPersonalCourse(draft);
    upsert(course);
    await openCourse(course.id);
    message.value = current ? '课程信息已保存。' : '课程已创建，可以导入一份或多份讲义。';
  });
}

function selectFiles(event: Event) {
  files.value = Array.from((event.target as HTMLInputElement).files ?? []);
}

function uploadFiles() {
  const id = selectedId.value;
  if (!id || !files.value.length) return;
  return run('正在导入课程讲义…', async () => {
    const queue = [...files.value];
    results.value = [];
    for (const [index, file] of queue.entries()) {
      busy.value = `正在处理讲义 ${index + 1} / ${queue.length}…`;
      try {
        if (!/\.pdf$/i.test(file.name) || file.size > 8 * 1024 * 1024) {
          throw new Error('请选择 8 MiB 以内的 PDF。');
        }
        const result = await uploadKnowledgeDocument(id, file, topicId.value);
        const passed = result.index_status === 'indexed';
        results.value.push({ filename: file.name, passed, detail: passed ? '索引完成' : result.index_error || '未完成索引' });
      } catch (failure) {
        results.value.push({ filename: file.name, passed: false, detail: failure instanceof Error ? failure.message : '上传失败' });
      }
    }
    files.value = [];
    if (fileInput.value) fileInput.value.value = '';
    await loadDocs(id);
  });
}

function activate(active: boolean) {
  const course = selected.value;
  if (!course) return;
  return run(active ? '正在启用课程…' : '正在归档课程…', async () => {
    upsert(await setPersonalCourseActivation(course.id, active));
    message.value = active ? '课程已启用，可以进入课程知识库或开始辅导。' : '课程已归档，资料保留，可再次启用。';
  });
}

function reindex(document: KnowledgeDocument) {
  return run('正在重建索引…', async () => {
    try {
      const task = await reindexKnowledgeDocument(document.id);
      await waitForAgentTask(normalizeTaskId(task));
      message.value = '已完成索引。';
    } finally {
      const [library] = await Promise.all([listPersonalCourses(), loadDocs(document.course_id)]);
      courses.value = library;
    }
  });
}

function removeDocument(document: KnowledgeDocument) {
  if (!window.confirm(`从此课程移除「${document.filename}」？`)) return;
  return run('正在移除讲义…', async () => {
    await deleteKnowledgeDocument(document.id);
    await loadDocs(document.course_id);
    message.value = '已移除讲义及其索引。';
  });
}

onMounted(loadLibrary);
</script>

<template>
  <main class="personal-courses ai-page-bg page-enter" aria-labelledby="personal-courses-title">
    <header class="course-hero">
      <div>
        <p class="privacy-label">仅自己可见</p>
        <h1 id="personal-courses-title">我的自建课程</h1>
        <p>把多份讲义整理成一门课，用同一套资料进行辅导、资源生成和练习。</p>
      </div>
      <button class="primary" type="button" :disabled="!libraryLoaded || Boolean(busy)" @click="openForm()">新建个人课程</button>
    </header>

    <p v-if="busy || message" class="work-status" role="status">{{ busy || message }}</p>
    <div v-if="error" class="work-status is-error" role="alert">
      {{ error }}
      <button v-if="!libraryLoaded" class="quiet" type="button" @click="loadLibrary">重试加载</button>
      <button v-else-if="selectedId && !documentsLoaded" class="quiet" type="button" @click="selectCourse(selectedId)">重试资料列表</button>
    </div>

    <div class="study-grid">
      <aside class="course-rail surface">
        <h2>课程列表</h2>
        <p v-if="libraryLoaded && !courses.length" class="secondary-text">还没有自建课程。</p>
        <ul>
          <li v-for="course in courses" :key="course.id">
            <button class="course-entry" type="button" :disabled="Boolean(busy)" :aria-pressed="course.id === selectedId && !formOpen" @click="selectCourse(course.id)">
              <strong>{{ course.name }}</strong>
              <span>{{ statusLabels[course.status] }}</span>
            </button>
          </li>
        </ul>
      </aside>

      <div class="course-workspace">
        <form v-if="formOpen" class="surface course-form" @submit.prevent="saveCourse">
          <h2>{{ editing ? '编辑课程信息' : '新建个人课程' }}</h2>
          <label>课程名称<input v-model="name" required maxlength="100" placeholder="例如：数据库系统原理" :disabled="Boolean(busy)" /></label>
          <label>课程介绍（选填）<textarea v-model="description" rows="2" maxlength="4000" placeholder="写下这门课的范围或学习目标" :disabled="Boolean(busy)" /></label>
          <label>知识点（每行一项）<textarea v-model="topics" rows="4" placeholder="关系模型&#10;SQL 查询&#10;事务隔离" :disabled="Boolean(busy)" /></label>
          <p class="secondary-text">留空时使用课程名称作为第一个知识点。之后可以补充知识点，按章节关联讲义。</p>
          <label class="course-model-consent"><input v-model="allowCourseModel" type="checkbox" :disabled="Boolean(busy)" /> <span>允许网站 AI 读取本课程的相关讲义摘录，用于生成学习资源和测验</span></label>
          <div class="actions">
            <button class="primary" type="submit" :disabled="Boolean(busy)">{{ editing ? '保存课程' : '创建课程' }}</button>
            <button class="quiet" type="button" :disabled="Boolean(busy)" @click="formOpen = false">取消</button>
          </div>
        </form>

        <template v-else-if="selected">
          <section class="surface course-detail" aria-label="自建课程概览">
            <div>
              <p class="privacy-label">{{ statusLabels[selected.status] }} · {{ indexedCount }} 份讲义可检索</p>
              <h2>{{ selected.name }}</h2>
              <p v-if="selected.description" class="secondary-text">{{ selected.description }}</p>
            </div>
            <button class="quiet" type="button" :disabled="Boolean(busy)" @click="openForm(selected)">编辑课程</button>
            <ul v-if="selected.topics.length" class="topic-list" aria-label="课程知识点">
              <li v-for="topic in selected.topics" :key="topic.id">{{ topic.name }}</li>
            </ul>
          </section>

          <section class="surface library" aria-labelledby="personal-library-title">
            <h2 id="personal-library-title">课程资料</h2>
            <form class="course-form upload-form" @submit.prevent="uploadFiles">
              <label>选择课程 PDF（可多选）
                <input ref="fileInput" type="file" multiple accept=".pdf,application/pdf" :disabled="Boolean(busy)" @change="selectFiles" />
              </label>
              <label>关联知识点
                <select v-model="topicId" :disabled="Boolean(busy)">
                  <option :value="undefined">整门课程</option>
                  <option v-for="topic in selected.topics" :key="topic.id" :value="topic.id">{{ topic.name }}</option>
                </select>
              </label>
              <p class="secondary-text">每份最多 8 MiB、100 页。请选择正文可复制的 PDF。</p>
              <button class="primary" type="submit" :disabled="Boolean(busy) || !files.length">
                {{ files.length ? `导入 ${files.length} 份讲义` : '导入讲义' }}
              </button>
            </form>
            <ul v-if="results.length" class="upload-results" aria-live="polite">
              <li v-for="(result, index) in results" :key="index" :class="{ 'is-error': !result.passed }">{{ result.filename }} · {{ result.detail }}</li>
            </ul>
            <p v-if="documentsLoaded && !documents.length" class="secondary-text">导入讲义后，可在这里查看索引结果和原文。</p>
            <ul v-if="documents.length" class="document-list">
              <li v-for="document in documents" :key="document.id">
                <div>
                  <strong>{{ document.filename }}</strong>
                  <small>{{ document.index_status === 'indexed' ? '可检索' : document.index_status === 'failed' ? '索引失败' : '待索引' }} · {{ selected.topics.find((topic) => topic.id === document.knowledge_point_id)?.name ?? '整门课程' }}</small>
                  <small v-if="document.index_error" class="is-error">{{ document.index_error }}</small>
                </div>
                <div class="actions">
                  <button v-if="document.index_status === 'indexed'" class="quiet" type="button" :disabled="Boolean(busy)" @click="preview?.open(document.id, 1, document.filename)">查看原文</button>
                  <button v-else class="quiet" type="button" :disabled="Boolean(busy)" @click="reindex(document)">重建索引</button>
                  <button class="quiet" type="button" :disabled="Boolean(busy)" @click="removeDocument(document)">移除</button>
                </div>
              </li>
            </ul>
          </section>

          <section class="surface learning-actions" aria-labelledby="study-entry-title">
            <h2 id="study-entry-title">开始学习</h2>
            <template v-if="selected.status === 'active'">
              <nav class="study-links" aria-label="自建课程学习入口">
                <a v-for="destination in destinations" :key="destination.path" :href="coursePath(destination.path, selected.id)">
                  <strong>{{ destination.label }}</strong><span aria-hidden="true">→</span><small>{{ destination.caption }}</small>
                </a>
              </nav>
              <div class="actions">
                <a class="quiet" :href="coursePath('/knowledge-base', selected.id)">打开课程知识库</a>
                <button class="quiet" type="button" :disabled="Boolean(busy)" @click="activate(false)">归档课程</button>
              </div>
            </template>
            <template v-else>
              <p class="secondary-text">至少一份讲义完成索引后，启用课程即可进入辅导、资源生成、学习路径和测验。</p>
              <button class="primary" type="button" :disabled="Boolean(busy) || !documentsLoaded || !indexedCount" @click="activate(true)">启用课程</button>
            </template>
          </section>
        </template>

        <section v-else-if="libraryLoaded" class="surface empty-course">
          <h2>从一门课程开始</h2>
          <p>先给课程命名，再添加讲义。资料可以分批上传，已索引的讲义会一起进入课程知识库。</p>
          <button class="primary" type="button" @click="openForm()">创建第一门课程</button>
        </section>
      </div>
    </div>

    <details class="legacy-pdf surface" :open="props.reviewDemo">
      <summary>单份 PDF 快速辅导</summary>
      <PersonalPdfTutor :review-demo="props.reviewDemo" embedded />
    </details>
    <CoursePdfPreview ref="preview" />
  </main>
</template>

<style scoped>
.course-form .course-model-consent { display: flex; align-items: flex-start; gap: 8px; }
.course-form .course-model-consent input { width: 16px; min-height: 16px; margin: 2px 0 0; flex: 0 0 16px; accent-color: #087766; }
.personal-courses {
  --course-ink: #153c36;
  --course-muted: #536d64;
  --course-accent: #106b5c;
  --course-border: #d6e8e1;
  color: var(--course-ink);
  display: grid;
  gap: 18px;
  width: min(1240px, 100%);
  padding: clamp(16px, 3vw, 36px);
  margin-inline: auto;
}
.course-hero, .surface { border: 1px solid var(--course-border); border-radius: 24px; }
.course-hero {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 20px;
  flex-wrap: wrap;
  padding: clamp(22px, 4vw, 44px);
  background: linear-gradient(115deg, #e6f6ef 0%, #f9f6e8 100%);
  box-shadow: 0 14px 32px #143e3220;
}
.course-hero h1 { margin: 7px 0 9px; line-height: 1.13; font-size: clamp(2rem, 4vw, 3.4rem); letter-spacing: -.035em; }
.course-hero p:last-child { margin: 0; color: var(--course-muted); }
.privacy-label { margin: 0; color: #116453; font-size: .84rem; font-weight: 700; }
.surface { min-width: 0; background: #fffefbf5; padding: clamp(15px, 2.4vw, 26px); box-shadow: 0 10px 28px #183f3210; }
.surface h2 { margin: 0; font-size: 1.2rem; }
.secondary-text { margin: 0; color: var(--course-muted); font-size: .91rem; }
.study-grid { display: grid; grid-template-columns: minmax(185px, 240px) minmax(0, 1fr); gap: 18px; align-items: start; }
.course-rail { display: grid; gap: 10px; }
ul { list-style: none; margin: 0; padding: 0; }
.course-rail ul, .course-workspace, .library, .course-form, .learning-actions, .empty-course { display: grid; gap: 13px; }
button, a { font: inherit; }
.primary, .quiet {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  justify-self: start;
  min-height: 40px;
  padding: 7px 13px;
  border: 1px solid transparent;
  border-radius: 12px;
  text-decoration: none;
  font-weight: 650;
  cursor: pointer;
}
.primary { background: var(--course-accent); color: white; }
.primary:hover:not(:disabled) { background: #0b584c; }
.quiet { color: #165c50; border-color: var(--course-border); background: #f0f7f4; }
.quiet:hover:not(:disabled) { background: #e7f3ee; }
button:disabled { opacity: .55; cursor: default; }
button:focus-visible, a:focus-visible, input:focus-visible, select:focus-visible, textarea:focus-visible { outline: 2px solid #208977; outline-offset: 3px; }
.course-entry {
  display: flex;
  width: 100%;
  justify-content: space-between;
  gap: 8px;
  text-align: left;
  color: inherit;
  background: #fbfdfb;
  border: 1px solid var(--course-border);
  border-radius: 13px;
  padding: 11px;
  cursor: pointer;
}
.course-entry[aria-pressed="true"] { background: #e3f4ed; border-color: #81baa9; }
.course-entry strong, .document-list strong { overflow-wrap: anywhere; }
.course-entry span { font-size: .75rem; color: var(--course-muted); white-space: nowrap; }
.course-detail { display: grid; grid-template-columns: 1fr auto; align-items: start; gap: 13px; }
.course-detail h2 { margin-block: 5px; overflow-wrap: anywhere; font-size: clamp(1.3rem, 2.3vw, 1.85rem); }
.topic-list { grid-column: 1 / -1; display: flex; gap: 7px; flex-wrap: wrap; }
.topic-list li { padding: 4px 9px; border-radius: 99px; background: #eef6f0; color: #275c4e; font-size: .84rem; overflow-wrap: anywhere; }
.course-form label { display: grid; align-content: start; gap: 6px; min-width: 0; font-size: .92rem; font-weight: 650; }
.course-form input, .course-form textarea, .course-form select {
  min-width: 0; width: 100%; border: 1px solid #b9d4ca; border-radius: 10px;
  padding: 9px 10px; color: var(--course-ink); background: #fff; font: inherit; font-weight: 400;
}
.course-form input[type="file"] { font-size: .84rem; }
.course-form input::file-selector-button { border: 0; border-radius: 7px; padding: 6px 9px; margin-right: 7px; background: #e6f5ef; color: #165c50; cursor: pointer; }
.upload-form { grid-template-columns: minmax(0, 2fr) minmax(0, 1fr); padding: 14px; border-radius: 15px; background: #f0f7f3; }
.upload-form p { grid-column: 1 / -1; }
.actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.document-list { display: grid; }
.document-list li { display: flex; justify-content: space-between; flex-wrap: wrap; align-items: center; gap: 9px; border-top: 1px solid var(--course-border); padding-block: 11px; }
.document-list small { display: block; color: var(--course-muted); margin-top: 4px; }
.study-links { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(145px, 100%), 1fr)); gap: 9px; }
.study-links a { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 6px; padding: 12px; border-radius: 12px; border: 1px solid var(--course-border); color: #174f45; background: #f4faf6; text-decoration: none; }
.study-links a:hover { border-color: #7cb6a3; background: #eaf6ef; }
.study-links small { grid-column: 1 / -1; color: var(--course-muted); }
.empty-course { min-height: 180px; align-content: center; }
.empty-course p { margin: 0; color: var(--course-muted); }
.work-status { margin: 0; padding: 10px 13px; border-radius: 10px; background: #ebf6ef; }
.is-error, .document-list .is-error { color: #9b3330; }
.upload-results { font-size: .9rem; overflow-wrap: anywhere; }
.legacy-pdf { padding-block: 14px; }
.legacy-pdf summary { cursor: pointer; font-weight: 650; }
@media (max-width: 740px) {
  .study-grid { grid-template-columns: minmax(0, 1fr); }
  .course-rail ul { grid-template-columns: repeat(auto-fit, minmax(min(155px, 100%), 1fr)); }
}
@media (max-width: 465px) {
  .upload-form, .course-detail { grid-template-columns: minmax(0, 1fr); }
}
</style>
