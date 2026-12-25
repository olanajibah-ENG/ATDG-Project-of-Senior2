/**
 * Unified API Service - replaces direct fetch calls with consistent axios usage
 * Uses the same apiClient configuration for all requests
 */

import apiClient from './apiClient';
import logger from '../utils/logger';
import { backendZipPaths, deletedByUpload, listZipEntries } from './zipPreview';

// Helper: format file size for logging
const formatFileSize = (bytes: number): string => {
  if (bytes === 0) return '0 Bytes';
  const k = 1024;
  const sizes = ['Bytes', 'KB', 'MB', 'GB'];
  const i = Math.floor(Math.log(bytes) / Math.log(k));
  return parseFloat((bytes / Math.pow(k, i)).toFixed(2)) + ' ' + sizes[i];
};


/** Result of a finished upload task (GET /api/upm/tasks/{id}/ with status "completed"). */
export interface UploadTaskResult {
  task_id?: string;
  status?: string;
  version_number?: number | null;
  file_count?: number;
  mysql_saved?: Record<string, unknown>;
  [k: string]: unknown;
}

/** Counters of one project version. A field is null when the back end did not send it. */
export interface VersionChanges {
  version_number: number;
  total: number | null;
  added: number | null;
  modified: number | null;
  deleted: number | null;
}

export const versionChangesFrom = (v: any): VersionChanges => {
  const n = (x: unknown): number | null => (typeof x === 'number' && Number.isFinite(x) ? x : null);
  return {
    version_number: v.version_number,
    total: n(v.total_files),
    added: n(v.new_files),
    modified: n(v.modified_files),
    deleted: n(v.deleted_files),
  };
};

/** "2 new, 1 modified, 1 deleted" (or Arabic). Counters that are null or 0 are left out. */
export const describeVersionChanges = (c: VersionChanges | null, lang: string = 'en'): string => {
  if (!c) return '';
  const ar = lang === 'ar';
  const parts: string[] = [];
  if (c.added) parts.push(ar ? `${c.added} جديد` : `${c.added} new`);
  if (c.modified) parts.push(ar ? `${c.modified} معدّل` : `${c.modified} modified`);
  if (c.deleted) parts.push(ar ? `${c.deleted} محذوف` : `${c.deleted} deleted`);
  return parts.join(ar ? '، ' : ', ');
};

/**
 * The back end refused the upload on purpose and saved NOTHING.
 *   code "mass_deletion"  -> a full upload would delete half the project or more; the user may confirm
 *   code "ambiguous_name" -> a file name matches more than one file of the previous version
 */
export class UploadRejectedError extends Error {
  code: string;
  wouldDelete: string[];
  topFolder: { top_folder: string; zip_has_it: boolean } | null;
  constructor(body: any) {
    super(typeof body?.error === 'string' && body.error ? body.error : 'The upload was refused by the server.');
    this.name = 'UploadRejectedError';
    this.code = typeof body?.code === 'string' ? body.code : 'rejected';
    this.wouldDelete = Array.isArray(body?.would_delete) ? body.would_delete.map(String) : [];
    this.topFolder = body?.top_folder && typeof body.top_folder === 'object' ? body.top_folder : null;
  }
  get isMassDeletion(): boolean {
    return this.code === 'mass_deletion';
  }
}

class UnifiedApiService {
  /**
   * Generate class diagram for a code file
   * This is the specific fix for the 404 errors in DocumentGenerationPage
   */
  static async generateClassDiagram(codeFileId: string, projectId: string) {
    try {
      logger.log('🎯 Generating class diagram with unified API service');
      logger.log(`📁 Code File ID: ${codeFileId}`);
      logger.log(`🏗️ Project ID: ${projectId}`);

      // Use the correct endpoint that works in Postman
      const response = await apiClient.post('/api/analysis/analyze/', {
        code_file_id: codeFileId,
        analysis_type: 'class_diagram'
      });

      logger.log('✅ Class diagram generation started:', response.data);
      return response.data;
    } catch (error) {
      logger.error('❌ Failed to generate class diagram:', error);
      throw error;
    }
  }

  /**
   * Save artifact to backend
   */
  static async saveArtifact(artifactData: any) {
    try {
      const formData = new FormData();
      formData.append('file', artifactData.file);
      if (artifactData.filename) formData.append('filename', artifactData.filename);
      if (artifactData.projectId) formData.append('project_id', artifactData.projectId);

      const response = await apiClient.post('/api/analysis/codefiles/', formData, {
        headers: { 'Content-Type': 'multipart/form-data' }
      });

      return response.data;
    } catch (error) {
      logger.error('❌ Failed to save artifact:', error);
      throw error;
    }
  }


  /**
   * Get project artifacts
   */
  static async getProjectArtifacts(projectId: string, filters?: any) {
    try {
      const params = new URLSearchParams();
      params.append('project_id', projectId);

      if (filters?.file_id) params.append('file_id', filters.file_id);
      if (filters?.artifact_type) params.append('artifact_type', filters.artifact_type);

      const response = await apiClient.get(`/api/analysis/analysis-results/?${params.toString()}`);
      return response.data;
    } catch (error) {
      logger.error('❌ Failed to get project artifacts:', error);
      throw error;
    }
  }

  /**
   * Update existing artifact
   */
  static async updateArtifact(artifactId: string, updateData: any) {
    try {
      const response = await apiClient.put(`/api/analysis/codefiles/${artifactId}/`, updateData);
      return response.data;
    } catch (error) {
      logger.error('❌ Failed to update artifact:', error);
      throw error;
    }
  }

  /**
   * Get analysis results
   */
  static async getAnalysisResults(codeFileId?: string) {
    try {
      const url = codeFileId
        ? `/api/analysis/analysis-results/?code_file_id=${codeFileId}`
        : '/api/analysis/analysis-results/';

      const response = await apiClient.get(url);
      return response.data;
    } catch (error) {
      logger.error('❌ Failed to get analysis results:', error);
      throw error;
    }
  }

  /**
   * Export analysis result
   */
  static async exportAnalysis(analysisId: string, params: {
    format?: 'pdf' | 'md' | 'html' | 'xml';
    type?: 'high' | 'low' | 'high_level' | 'low_level' | 'detailed';
    mode?: 'display' | 'download';
  } = {}) {
    try {
      // URL: /api/analysis/export/{id}/?format=...&type=...
      // export_doc view handles both ObjectId (file) and project UUID
      const queryParams = new URLSearchParams(params as any).toString();
      const url = `/api/analysis/export/${analysisId}/?${queryParams}`;

      logger.log('🔗 Export URL:', url);
      logger.log('📤 Export params:', params);

      const response = await apiClient.get(url, {
        responseType: 'blob'
      });

      logger.log('📡 Response status:', response.status);
      logger.log('📡 Response headers:', response.headers);
      logger.log('📦 Blob type:', response.data.type);
      logger.log('📦 Blob size:', response.data.size);

      // Validate blob for PDF
      if (params.format === 'pdf') {
        const arrayBuffer = await response.data.slice(0, 4).arrayBuffer();
        const uint8Array = new Uint8Array(arrayBuffer);
        const header = String.fromCharCode.apply(null, Array.from(uint8Array));
        logger.log('🔍 File header:', header);

        if (header !== '%PDF') {
          logger.error('❌ Server did not return a valid PDF file');
          logger.error('❌ File header:', header);
          logger.error('❌ Expected: %PDF');
          throw new Error('Server returned invalid PDF file. The backend might be returning Python code instead of PDF.');
        }
      }

      return response.data;
    } catch (error) {
      logger.error('❌ Failed to export analysis:', error);
      throw error;
    }
  }

  /**
   * Download generated file
   */
  static async downloadGeneratedFile(fileId: string) {
    try {
      const response = await apiClient.get(`/api/analysis/download-generated-file/${fileId}/`, {
        responseType: 'blob'
      });
      return response.data;
    } catch (error) {
      logger.error('❌ Failed to download generated file:', error);
      throw error;
    }
  }

  /**
   * رفع ZIP/مجلد كامل للمشروع
   * POST /api/upm/projects/{project_id}/folder-upload/
   */
  static async folderUpload(projectId: string, zipFile: File, options: { confirmDeletions?: boolean } = {}) {
    try {
      logger.log('📁 Uploading folder/ZIP for project:', projectId);
      logger.log('📦 ZIP file:', zipFile.name, formatFileSize(zipFile.size));

      const formData = new FormData();
      formData.append('file', zipFile);
      // Only after the user saw the "this upload deletes files" window and agreed.
      if (options.confirmDeletions) formData.append('confirm_deletions', 'true');

      // Don't set Content-Type — axios will set multipart/form-data with boundary automatically
      const response = await apiClient.post(
        `/api/upm/projects/${projectId}/folder-upload/`,
        formData,
        {
          headers: { 'Content-Type': undefined },
          timeout: 120000, // 2 minutes for large ZIP files
          onUploadProgress: (progressEvent) => {
            const percent = progressEvent.total
              ? Math.round((progressEvent.loaded * 100) / progressEvent.total)
              : 0;
            logger.log(`📤 Upload progress: ${percent}%`);
          },
        }
      );

      logger.log('✅ Folder uploaded successfully:', response.data);
      return response.data; // 202: { task_id, status, message, project_id, check_status }  → follow it with waitForUploadTask
    } catch (error) {
      logger.error('❌ Failed to upload folder:', error);
      throw error;
    }
  }

  /**
   * بدء تحليل مشروع كامل
   * POST /api/analysis/analyze-project/
   */
  static async analyzeProject(projectId: string) {
    try {
      logger.log('🔬 Starting project analysis for:', projectId);

      const response = await apiClient.post('/api/analysis/analyze-project/', { project_id: projectId });

      logger.log('✅ Project analysis started:', response.data);
      return response.data; // { message, project_id, task_id }
    } catch (error) {
      logger.error('❌ Failed to start project analysis:', error);
      throw error;
    }
  }

  /**
   * الحصول على حالة تحليل المشروع
   * GET /api/analysis/analyze-project/?project_id={id}
   */
  static async getAnalyzeProjectStatus(projectId: string) {
    try {
      const response = await apiClient.get(`/api/analysis/analyze-project/?project_id=${projectId}`);
      return response.data;
      // { _id, project_id, status: "COMPLETED"|"IN_PROGRESS"|"FAILED", analysis_ids, dependency_graph, contexts }
    } catch (error) {
      logger.error('❌ Failed to get project status:', error);
      throw error;
    }
  }

  /**
   * الحصول على class diagram للمشروع الكامل
   * GET /api/analysis/project-class-diagram/{project_id}/
   */
  static async getProjectClassDiagram(projectId: string) {
    try {
      logger.log('📊 Fetching project class diagram for:', projectId);

      const response = await apiClient.get(`/api/analysis/project-class-diagram/${projectId}/`);

      logger.log('✅ Project class diagram fetched:', response.data);
      return response.data;
      // { project_id, status, total_classes, project_class_diagram: { classes, relationships } }
    } catch (error) {
      logger.error('❌ Failed to get project class diagram:', error);
      throw error;
    }
  }

  /**
   * توليد شرح AI للكود (high_level أو low_level)
   * POST /api/analysis/ai-explanations/generate-explanation/
   */
  static async generateExplanation(analysisId: string, type: 'high_level' | 'low_level') {
    try {
      logger.log('🤖 Generating explanation:', { analysisId, type });

      const response = await apiClient.post('/api/analysis/ai-explanations/generate-explanation/', {
        analysis_id: analysisId,
        type,
      });

      logger.log('✅ Explanation task started:', response.data);
      return response.data; // { task_id, status, message, analysis_id, type }
    } catch (error) {
      logger.error('❌ Failed to generate explanation:', error);
      throw error;
    }
  }

  /**
   * فحص حالة مهمة الشرح
   * GET /api/analysis/ai-explanations/task-status/?task_id={id}
   */
  static async getExplanationTaskStatus(taskId: string) {
    try {
      const response = await apiClient.get(`/api/analysis/ai-explanations/task-status/?task_id=${taskId}`);
      return response.data;
    } catch (error) {
      logger.error('❌ Failed to get explanation task status:', error);
      throw error;
    }
  }

  /**
   * تصدير الوثيقة (PDF أو Markdown)
   * GET /api/analysis/export/{analysis_id}/?format=pdf|md&type=low_level|high_level&mode=download|display
   * يستخدم analysis_id الخاص بالشرح المولد
   */
  static async exportDocument(analysisId: string, params: {
    format: 'pdf' | 'md';
    type: 'low_level' | 'high_level';
    mode: 'download' | 'display';
  }) {
    try {
      logger.log('📄 Exporting document:', { analysisId, ...params });

      const queryString = new URLSearchParams(params as any).toString();
      const response = await apiClient.get(`/api/analysis/export/${analysisId}/?${queryString}`, {
        responseType: 'blob',
      });

      logger.log('✅ Document exported, size:', response.data.size);
      return response.data as Blob;
    } catch (error) {
      logger.error('❌ Failed to export document:', error);
      throw error;
    }
  }

  /**
   * Upload files with project_id
   * Uses /api/upm/projects/{project_id}/folder-upload/ which correctly
   * saves content to GridFS and triggers analysis via Celery.
   */
  static async uploadFilesWithProject(data: {
    files: File[];
    project_id: string;
    language: string;
    version: string;
    codeName?: string;
    githubUrl?: string;
    zipFile?: File;
    confirmDeletions?: boolean;
  }) {
    try {
      const formData = new FormData();

      // Append all files under the 'files' key
      for (const file of data.files) {
        formData.append('files', file);
      }

      // 'paths' = one entry per file, same order. A browser only knows folders when the files came
      // from a folder picker (webkitRelativePath); otherwise we send names only and the back end
      // matches them to the previous version (and answers "ambiguous_name" if a name matches twice).
      const relPaths = data.files.map((f) => (f as File & { webkitRelativePath?: string }).webkitRelativePath || '');
      if (relPaths.length > 0 && relPaths.every((p) => p !== '')) {
        for (const p of relPaths) formData.append('paths', p);
      }
      if (data.confirmDeletions) formData.append('confirm_deletions', 'true');

      // POST to folder-upload — handles single/multiple files, ZIP, versioning, GridFS + analysis
      const response = await apiClient.post(
        `/api/upm/projects/${data.project_id}/folder-upload/`,
        formData,
        {
          headers: { 'Content-Type': undefined }, // let axios set multipart boundary
          timeout: 120000,
        }
      );

      logger.log('✅ Files uploaded via folder-upload:', response.data);
      return response.data; // { task_id, status, message, project_id, check_status }
    } catch (error) {
      logger.error('❌ Failed to upload files:', error);
      throw error;
    }
  }

  /**
   * ربط مشروع بمستودع GitHub
   * POST /api/upm/projects/{projectId}/github/connect/
   */
  static async connectGithubRepo(projectId: string, data: {
    repo_url: string;
    branch: string;
    github_token?: string;
  }) {
    try {
      logger.log('🔗 Connecting GitHub repo for project:', projectId);
      const response = await apiClient.post(
        `/api/upm/projects/${projectId}/github/connect/`,
        data
      );
      logger.log('✅ GitHub repo connected');
      return response.data;
    } catch (error) {
      logger.error('❌ Failed to connect GitHub repo');
      throw error;
    }
  }

  /**
   * Get generated files for specific project
   */
  static async getProjectGeneratedFiles(projectId: string) {
    try {
      const response = await apiClient.get(`/api/analysis/generated-files/?project_id=${projectId}`);
      return response.data;
    } catch (error) {
      logger.error('❌ Failed to get project generated files:', error);
      throw error;
    }
  }

  /**
   * Follow an upload task until it ends.
   * GET /api/upm/tasks/{task_id}/   (polled every few seconds)
   *   pending | processing      -> keep waiting
   *   completed (200)           -> returns { version_number, file_count, ... }
   *   rejected  (409)           -> throws UploadRejectedError (nothing was saved)
   *   failed    (500)           -> throws Error with the server's reason
   *   404 / 410 (task unknown or its result expired) -> throws Error
   * Axios throws on 409/500, so the body is read from error.response.
   */
  static async waitForUploadTask(
    taskId: string,
    options: { maxWaitMs?: number; intervalMs?: number; onTick?: (status: string) => void } = {}
  ): Promise<UploadTaskResult> {
    const { maxWaitMs = 300000, intervalMs = 2500, onTick } = options;
    const deadline = Date.now() + maxWaitMs;
    let networkErrors = 0;

    while (Date.now() < deadline) {
      await new Promise((resolve) => setTimeout(resolve, intervalMs));

      let body: any;
      let httpStatus = 200;
      try {
        const res = await apiClient.get(`/api/upm/tasks/${encodeURIComponent(taskId)}/`);
        body = res.data;
        networkErrors = 0;
      } catch (err: any) {
        if (!err?.response) {
          // network blip: tolerate a few in a row, then give up
          if (++networkErrors >= 5) throw err;
          continue;
        }
        httpStatus = err.response.status;
        body = err.response.data ?? {};
        if (![409, 410, 404, 500].includes(httpStatus)) throw err;
      }

      const status: string = String(body?.status ?? '').toLowerCase();
      onTick?.(status);
      logger.log(`⏳ Upload task ${taskId}: ${status || httpStatus}`);

      if (status === 'completed') return body as UploadTaskResult;
      if (status === 'rejected') throw new UploadRejectedError(body);
      if (status === 'failed') throw new Error(body?.error ? `Upload failed: ${body.error}` : 'Upload failed on the server.');
      if (status === 'expired' || status === 'unknown' || httpStatus === 404 || httpStatus === 410) {
        throw new Error(body?.message || 'The upload task could not be found. Check the project versions to see whether it was saved.');
      }
      // pending / processing / anything else: keep polling
    }
    throw new Error('Timed out waiting for the upload to finish. Check the project versions before uploading again.');
  }

  /**
   * Upload (ZIP or loose files) and wait until the back end has saved the new version.
   * Throws UploadRejectedError when the back end refuses on purpose (mass_deletion, ambiguous_name).
   */
  static async uploadAndWait(args: {
    projectId: string;
    zipFile?: File;
    files?: File[];
    confirmDeletions?: boolean;
    language?: string;
    version?: string;
    codeName?: string;
  }): Promise<UploadTaskResult & { project_id: string }> {
    const queued = args.zipFile
      ? await UnifiedApiService.folderUpload(args.projectId, args.zipFile, { confirmDeletions: args.confirmDeletions })
      : await UnifiedApiService.uploadFilesWithProject({
          files: args.files ?? [],
          project_id: args.projectId,
          language: args.language ?? 'auto-detect',
          version: args.version ?? '',
          codeName: args.codeName,
          confirmDeletions: args.confirmDeletions,
        });

    const projectId: string = queued?.project_id || args.projectId;
    if (!queued?.task_id) {
      // Defensive: an older back end that answered synchronously has nothing to wait for.
      return { ...(queued ?? {}), project_id: projectId } as UploadTaskResult & { project_id: string };
    }
    const done = await UnifiedApiService.waitForUploadTask(queued.task_id);
    return { ...done, project_id: projectId };
  }

  /**
   * BEFORE uploading a ZIP: which files of the project's latest version this ZIP would delete.
   * (A ZIP upload replaces the whole project: a file that is not in it is deleted.)
   * Returns [] when nothing would be deleted or the project has no version yet, and null when it cannot be
   * worked out (unreadable ZIP, tree not reachable): then the upload simply goes on and the back end,
   * which still refuses an upload that deletes half the project or more, has the last word.
   */
  static async predictZipDeletions(projectId: string, zipFile: File): Promise<string[] | null> {
    const entries = await listZipEntries(zipFile);
    if (!entries) return null;
    try {
      const res = await apiClient.get(`/api/upm/projects/${projectId}/tree/`);
      const flat: any[] = Array.isArray(res.data?.flat_files) ? res.data.flat_files : [];
      const previous = flat.map((f) => String(f?.filepath ?? f?.filename ?? '')).filter(Boolean);
      return deletedByUpload(previous, backendZipPaths(entries));
    } catch (err: any) {
      return err?.response?.status === 404 ? [] : null; // 404 = the project has no version yet
    }
  }

  /**
   * Paths of the files a version deleted (GET .../tree/?version=N -> deleted_files).
   * Best effort: returns [] when the tree is not available.
   */
  static async getDeletedFiles(projectId: string, versionNumber: number): Promise<string[]> {
    try {
      const res = await apiClient.get(`/api/upm/projects/${projectId}/tree/`, { params: { version: versionNumber } });
      const list: any[] = Array.isArray(res.data?.deleted_files) ? res.data.deleted_files : [];
      return list.map((f) => String(f?.filepath ?? f?.filename ?? '')).filter(Boolean);
    } catch {
      return [];
    }
  }

  /**
   * Counters of one version (new / modified / deleted), read from the versions list.
   * Best effort: returns null when the list or the version is not available.
   */
  static async getVersionChanges(projectId: string, versionNumber?: number | null): Promise<VersionChanges | null> {
    try {
      const res = await apiClient.get(`/api/upm/projects/${projectId}/versions/`);
      const list: any[] = Array.isArray(res.data) ? res.data : res.data?.versions ?? [];
      const v = versionNumber != null ? list.find((x) => x.version_number === versionNumber) : list[0];
      return v ? versionChangesFrom(v) : null;
    } catch {
      return null;
    }
  }

  /**
   * Poll until AI service has received the uploaded files for a project.
   * The upload goes through UPM → Celery → AI (async), so we must wait
   * before triggering analysis.
   */
  static async waitForFilesInAI(
    projectId: string,
    expectedFileCount: number = 1,
    maxWaitMs: number = 120000,
    intervalMs: number = 3000
  ): Promise<void> {
    const deadline = Date.now() + maxWaitMs;
    let attempt = 0;

    while (Date.now() < deadline) {
      attempt++;
      await new Promise(resolve => setTimeout(resolve, intervalMs));

      try {
        // project-versions endpoint returns file_ids once AI has processed the upload
        const response = await apiClient.get(`/api/analysis/project-versions/${projectId}/`);
        const versions = response.data?.versions ?? response.data;
        if (Array.isArray(versions) && versions.length > 0) {
          const latestVersion = versions[versions.length - 1];
          const fileCount = latestVersion?.total_files ?? latestVersion?.file_ids?.length ?? 0;
          logger.log(`⏳ Waiting for AI files (attempt ${attempt}): found ${fileCount}/${expectedFileCount}`);
          if (fileCount >= expectedFileCount) {
            logger.log('✅ Files confirmed in AI service');
            return;
          }
        }
      } catch (e) {
        // 404 means not yet — keep waiting
        logger.log(`⏳ Waiting for AI files (attempt ${attempt}): not ready yet`);
      }
    }

    throw new Error('Timed out waiting for files to reach AI service. Please try again.');
  }

}

export default UnifiedApiService;
