"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { useDropzone } from "react-dropzone";
import { useQueryClient } from "@tanstack/react-query";
import {
  CheckCircle,
  FileText,
  FolderUp,
  Loader2,
  UploadCloud,
  XCircle,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { toast } from "sonner";
import { apiUrl, formatApiError } from "@/lib/api";
import { collectionsQueryKey, useCollections } from "@/lib/useCollections";
import { useAuth } from "@/lib/useAuth";

interface UploadFile {
  id: string;
  file: File;
  status: "uploading" | "processing" | "success" | "error";
  progress: number;
  error?: string;
  documentId?: string;
}

export interface UploadZoneProps {
  /** When provided, uploads go straight to this collection and no picker is shown. */
  collectionId?: string;
}

const MAX_SIZE = 100 * 1024 * 1024;

/** Maps upload failures to a message the user can act on. */
function messageForStatus(status: number, body: string): string {
  switch (status) {
    case 0:
      return "Network error — the upload could not reach the server.";
    case 400:
      return formatApiError(body, status, "Unsupported file type");
    case 401:
    case 403:
      return "Your session expired or you are not allowed to upload to this collection.";
    case 404:
      return "Collection not found. Pick another knowledge space and try again.";
    case 413:
      return formatApiError(body, status, "File too large. Maximum size is 100MB.");
    case 429:
      return formatApiError(
        body,
        status,
        "Upload limit reached. Wait a moment or upgrade your plan."
      );
    default:
      if (status >= 500) {
        return formatApiError(body, status, "Server error while ingesting the file.");
      }
      return formatApiError(body, status, "Upload failed");
  }
}

export function UploadZone({ collectionId }: UploadZoneProps = {}) {
  const [files, setFiles] = useState<UploadFile[]>([]);
  const [selectedCollection, setSelectedCollection] = useState<string>(
    collectionId ?? ""
  );
  const queryClient = useQueryClient();
  const { getAuthHeader } = useAuth();
  const { data: collections, isLoading: collectionsLoading } = useCollections();
  const xhrsRef = useRef<XMLHttpRequest[]>([]);

  // Abort any in-flight uploads when the component unmounts.
  useEffect(
    () => () => {
      xhrsRef.current.forEach((xhr) => xhr.abort());
      xhrsRef.current = [];
    },
    []
  );

  useEffect(() => {
    if (collectionId) {
      setSelectedCollection(collectionId);
      return;
    }
    if (!selectedCollection && collections && collections.length > 0) {
      setSelectedCollection(collections[0].id);
    }
  }, [collectionId, collections, selectedCollection]);

  const patchFile = useCallback((id: string, patch: Partial<UploadFile>) => {
    setFiles((prev) => prev.map((f) => (f.id === id ? { ...f, ...patch } : f)));
  }, []);

  /**
   * Real multipart upload against
   * POST /api/v1/collections/{collection_id}/documents/upload.
   * XMLHttpRequest is used because it is the only browser API that reports
   * upload (request body) progress.
   */
  const uploadFile = useCallback(
    (uploadFile: UploadFile, targetCollection: string) =>
      new Promise<void>((resolve) => {
        const body = new FormData();
        body.append("file", uploadFile.file, uploadFile.file.name);

        const xhr = new XMLHttpRequest();
        xhrsRef.current.push(xhr);
        xhr.open(
          "POST",
          apiUrl(`/collections/${targetCollection}/documents/upload`),
          true
        );

        Object.entries(getAuthHeader()).forEach(([key, value]) => {
          xhr.setRequestHeader(key, value);
        });

        if (xhr.upload) {
          xhr.upload.onprogress = (event: ProgressEvent) => {
            if (!event.lengthComputable) return;
            const progress = Math.min(
              99,
              Math.round((event.loaded / event.total) * 100)
            );
            patchFile(uploadFile.id, { progress });
          };
        }

        const fail = (status: number, responseText: string) => {
          const error = messageForStatus(status, responseText);
          patchFile(uploadFile.id, { status: "error", error, progress: 0 });
          toast.error(`${uploadFile.file.name}: ${error}`);
          resolve();
        };

        xhr.onload = () => {
          if (xhr.status < 200 || xhr.status >= 300) {
            fail(xhr.status, xhr.responseText);
            return;
          }
          let documentId: string | undefined;
          try {
            documentId = JSON.parse(xhr.responseText)?.document_id;
          } catch {
            documentId = undefined;
          }
          // The backend queues ingestion asynchronously — the transfer is done,
          // indexing continues server-side.
          patchFile(uploadFile.id, {
            status: "success",
            progress: 100,
            documentId,
          });
          toast.success(`${uploadFile.file.name} uploaded — indexing started`);
          queryClient.invalidateQueries({
            queryKey: ["documents", targetCollection],
          });
          queryClient.invalidateQueries({ queryKey: collectionsQueryKey });
          resolve();
        };

        xhr.onerror = () => fail(0, "");
        xhr.onabort = () => {
          patchFile(uploadFile.id, {
            status: "error",
            error: "Upload cancelled",
            progress: 0,
          });
          resolve();
        };

        xhr.send(body);
      }),
    [getAuthHeader, patchFile, queryClient]
  );

  const onDrop = useCallback(
    (acceptedFiles: File[]) => {
      const targetCollection = collectionId ?? selectedCollection;
      if (!targetCollection) {
        toast.error("Select a knowledge space before uploading.");
        return;
      }

      const validFiles = acceptedFiles.filter((f) => {
        if (f.size > MAX_SIZE) {
          toast.error(`File ${f.name} is too large (max 100MB)`);
          return false;
        }
        return true;
      });
      if (validFiles.length === 0) return;

      const newFiles: UploadFile[] = validFiles.map((file, index) => ({
        id: `${Date.now()}-${index}-${file.name}`,
        file,
        status: "uploading",
        progress: 0,
      }));

      setFiles((prev) => [...prev, ...newFiles]);
      newFiles.forEach((f) => {
        void uploadFile(f, targetCollection);
      });
    },
    [collectionId, selectedCollection, uploadFile]
  );

  const { getRootProps, getInputProps, isDragActive } = useDropzone({
    onDrop,
    accept: {
      "application/pdf": [".pdf"],
      "application/vnd.openxmlformats-officedocument.wordprocessingml.document": [".docx"],
      "text/plain": [".txt", ".md", ".csv"],
    },
  });

  const hasCollections = (collections?.length ?? 0) > 0;
  const uploadsDisabled = !collectionId && !selectedCollection;

  return (
    <div className="space-y-5">
      {!collectionId && (
        <div className="flex flex-col gap-2">
          <label
            htmlFor="upload-collection"
            className="text-xs font-semibold uppercase tracking-[0.18em] text-muted-foreground"
          >
            Destination knowledge space
          </label>
          <select
            id="upload-collection"
            aria-label="Destination knowledge space"
            value={selectedCollection}
            onChange={(e) => setSelectedCollection(e.target.value)}
            disabled={collectionsLoading || !hasCollections}
            className="h-11 rounded-xl border border-foreground/10 bg-white/45 px-3 text-sm dark:bg-white/[0.04]"
          >
            {collectionsLoading && <option value="">Loading collections...</option>}
            {!collectionsLoading && !hasCollections && (
              <option value="">No collections available</option>
            )}
            {collections?.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
          {!collectionsLoading && !hasCollections && (
            <p className="text-sm text-muted-foreground">
              Create a collection first — uploads must target a knowledge space.
            </p>
          )}
        </div>
      )}

      <div
        {...getRootProps()}
        aria-disabled={uploadsDisabled}
        className={`group relative flex min-h-72 cursor-pointer flex-col items-center justify-center overflow-hidden rounded-[1.5rem] border p-8 text-center transition duration-300 ${
          isDragActive
            ? "border-primary bg-primary/10 shadow-2xl shadow-blue-950/10"
            : "border-foreground/10 bg-white/40 hover:-translate-y-0.5 hover:bg-white/60 hover:shadow-xl dark:bg-white/[0.035] dark:hover:bg-white/[0.06]"
        } ${uploadsDisabled ? "opacity-60" : ""}`}
      >
        <input {...getInputProps()} />
        <div className="absolute inset-x-8 top-0 h-px bg-gradient-to-r from-transparent via-white/80 to-transparent dark:via-white/20" />
        <span className="mb-5 grid size-16 place-items-center rounded-3xl bg-foreground text-background shadow-lg transition duration-300 group-hover:scale-105">
          {isDragActive ? <FolderUp className="size-7" /> : <UploadCloud className="size-7" />}
        </span>
        <h3 className="text-2xl font-semibold tracking-tight">
          {isDragActive ? "Drop to secure ingest" : "Upload knowledge"}
        </h3>
        <p className="mt-3 max-w-md text-sm leading-6 text-muted-foreground">
          PDF, DOCX, TXT, MD, and CSV files are accepted. Each file can be up to 100MB.
        </p>
        <Button type="button" variant="secondary" className="mt-6 h-10 rounded-xl bg-white/70 px-4 dark:bg-white/[0.08]">
          Browse files
        </Button>
      </div>

      {files.length > 0 && (
        <div className="space-y-3">
          <div className="flex items-center justify-between">
            <h4 className="text-sm font-semibold uppercase tracking-[0.18em] text-muted-foreground">Uploads</h4>
            <span className="text-sm text-muted-foreground">{files.length} files</span>
          </div>
          {files.map((f) => (
            <div
              key={f.id}
              className="motion-rise rounded-2xl border border-foreground/10 bg-white/42 p-4 backdrop-blur transition hover:bg-white/62 dark:bg-white/[0.035]"
            >
              <div className="flex items-center justify-between gap-4">
                <div className="flex min-w-0 items-center gap-3">
                  <span className="grid size-11 place-items-center rounded-2xl bg-blue-500/12 text-primary">
                    <FileText className="size-5" />
                  </span>
                  <div className="min-w-0">
                    <p className="truncate text-sm font-medium">{f.file.name}</p>
                    <p className="text-xs text-muted-foreground">
                      {(f.file.size / 1024 / 1024).toFixed(2)} MB
                    </p>
                  </div>
                </div>
                <div className="flex shrink-0 items-center gap-3">
                  {f.status === "uploading" && (
                    <div className="flex items-center gap-2">
                      <span className="text-xs font-medium text-muted-foreground">{f.progress}%</span>
                      <Loader2 className="size-4 animate-spin text-primary" />
                    </div>
                  )}
                  {f.status === "processing" && <Loader2 className="size-5 animate-spin text-primary" />}
                  {f.status === "success" && <CheckCircle className="size-5 text-emerald-500" />}
                  {f.status === "error" && <XCircle className="size-5 text-red-500" />}
                </div>
              </div>
              {f.status === "error" && f.error && (
                <p role="alert" className="mt-3 text-sm text-red-500">
                  {f.error}
                </p>
              )}
              <div className="mt-4 h-2 overflow-hidden rounded-full bg-foreground/10">
                <div
                  className="h-full rounded-full bg-gradient-to-r from-blue-500 via-emerald-400 to-amber-300 transition-all duration-500"
                  style={{ width: `${f.progress}%` }}
                />
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
