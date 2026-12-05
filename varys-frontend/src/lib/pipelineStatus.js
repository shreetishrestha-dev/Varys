// The pipeline's tasks, in order. main.py writes "Started" before the first task and each
// task's `doneStatus` to the companies table when that task finishes. So a task is done once
// the current status has reached its doneStatus, and the first unfinished task is running.
// Names describe the task (not "... Completed") so they read right while pending or running.
export const PIPELINE_TASKS = [
  { id: "scraping", name: "Scraping Reddit", doneStatus: "Scraping Completed", progress: 15 },
  { id: "gathering", name: "Info gathering", doneStatus: "Info Gathering Completed", progress: 35 },
  { id: "preprocessing", name: "Preprocessing (new mentions)", doneStatus: "Preprocessing Completed", progress: 55 },
  { id: "population", name: "DB population", doneStatus: "DB Population Completed", progress: 75 },
  { id: "embedding", name: "Embedding", doneStatus: "Embedding Completed", progress: 95 },
  { id: "rag", name: "RAG retriever", doneStatus: "RAG Retriever Ready", progress: 100 },
];

// Every status main.py writes, in order, with the overall progress it represents.
// "preparing" is the companies table's default before a run starts. "Failed" is not in
// the list on purpose: a failed run has no running task.
const STATUS_PROGRESS = [
  ["preparing", 5],
  ["Started", 10],
  ...PIPELINE_TASKS.map((task) => [task.doneStatus, task.progress]),
  ["Completed", 100],
];

// A run that finished but couldn't enrich or insert some mentions ends as
// "Completed with N items left" (services/companies.completed_status). The next run retries them.
const ITEMS_LEFT_RE = /^completed with (\d+) items? left$/i;

// Mentions left over by a finished run, or 0.
export const getItemsLeft = (status) => {
  const match = ITEMS_LEFT_RE.exec(status || "");
  return match ? Number(match[1]) : 0;
};

// The run is over and didn't crash: every task ran, even if some mentions are left.
export const isRunFinished = (status) =>
  /^completed\b/i.test(status || "") ||
  (status || "").toLowerCase() === "rag retriever ready";

const statusIndex = (status) => {
  const normalized = /^completed\b/i.test(status || "") ? "completed" : (status || "").toLowerCase();
  return STATUS_PROGRESS.findIndex(([s]) => s.toLowerCase() === normalized);
};

// "completed" | "processing" | "pending" for one task, given the company's current status.
export const getStepStatus = (task, currentStatus) => {
  const current = statusIndex(currentStatus);
  // Unknown or "Failed": nothing is running, so don't show a spinner anywhere.
  if (current === -1) return "pending";
  if (current >= statusIndex(task.doneStatus)) return "completed";
  const running = PIPELINE_TASKS.find(
    (t) => statusIndex(t.doneStatus) > current
  );
  return running?.id === task.id ? "processing" : "pending";
};

// Overall progress (0-100) for the company's current status.
export const getCurrentProgress = (currentStatus) => {
  const index = statusIndex(currentStatus);
  return index === -1 ? 0 : STATUS_PROGRESS[index][1];
};
