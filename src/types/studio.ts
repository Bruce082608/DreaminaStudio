export type TaskType = 'text2video' | 'image2video' | 'multimodal2video' | 'frames2video' | 'multiframe2video' | 'text2image' | 'image2image' | 'image_upscale';
export type MediaKind = 'image' | 'video' | 'audio';
export type RunStatus = 'queued' | 'generating' | 'reconciling' | 'completed' | 'failed' | 'cancelled';
export type UploadStatus = 'queued' | 'uploading' | 'ready' | 'error';
export interface DraftReference {
  id: string; name: string; roleName: string; libraryName?: string; mediaKind: MediaKind;
  file: File | null; url: string; uploadId: string; uploadKey?: string; submissionUploadId?: string;
  uploadStatus?: UploadStatus; uploadError?: string;
  durationSeconds?: number;
}
export interface CreationDraft {
  taskType: TaskType; idea: string; draftDuration: number; ratio: string;
  selectedModel: string | null; draftResolution: string; generateNum: number;
  useCustomSize: boolean; customWidth: string; customHeight: string;
  references: DraftReference[]; transitions: { prompt: string; duration: string }[];
}
export interface UploadPolicy {
  maxFileBytes: Record<MediaKind, number>; maxTotalBytes: number;
  maxReferences: number; maxLibraryAssets: number; maxLibraryBytes?: number;
}
export interface UploadedMedia { id: string; name: string; mediaType: MediaKind; size?: number; createdAt?: number; durationSeconds?: number | null }
export interface GenerationPricing {
  videoModels: Record<string, number>; videoResolutionMultipliers: Record<string, number>;
  imageModels: Record<string, Record<string, number>>; imageUpscale: Record<string, number>;
  multiframePer5Seconds: number;
  /** Ark per-video quote = ceil(official token cost in 元 × arkCreditsPerYuan). */
  arkCreditsPerYuan?: number; arkMinimumCredits?: number;
  zexiCreditsPerYuan?: number; zexiMinimumCredits?: number;
  localVideoPerVideo?: number; creditYuanHint?: number;
}
export interface RunSummary {
  id: string; status: RunStatus; stage: string; progress: number; taskType: TaskType;
  idea: string; createdAt: number; updatedAt: number; mediaType: MediaKind;
  finalVideoUrl?: string | null; summaryOnly?: boolean;
}
