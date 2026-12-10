export interface User {
  id: number;
  name: string;
  email: string;
  role: "candidate" | "admin";
  created_at: string;
}

export interface AuthResponse {
  access_token: string;
  token_type: string;
  user: User;
}

export interface Exam {
  id: number;
  title: string;
  description: string;
  duration_minutes: number;
  total_marks: number;
  question_count: number;
  created_at: string;
}

export interface Question {
  id: number;
  exam_id: number;
  question_text: string;
  reference_answer: string;
  marks: number;
  question_type: string;
}

export interface AttemptStart {
  id: number;
  exam_id: number;
  started_at: string;
  status: string;
  expires_at: string;
  duration_seconds: number;
  total_marks: number;
  question_count: number;
}

export interface AttemptStatus {
  id: number;
  exam_id: number;
  started_at: string;
  submitted_at: string | null;
  status: string;
  total_score: number | null;
  expires_at: string;
  is_expired: boolean;
  remaining_seconds: number;
}

export interface Answer {
  id: number;
  attempt_id: number;
  question_id: number;
  answer_text: string;
  answer_source: "typed" | "voice";
  created_at: string;
  updated_at: string;
}

export interface QuestionScore {
  question_id: number;
  question_text: string;
  marks_awarded: number | null;
  max_marks: number;
  semantic_score: number | null;
  concept_score: number | null;
  relevance_score: number | null;
  feedback: string | null;
  status: string;
}

export interface Result {
  attempt_id: number;
  exam_id: number;
  exam_title: string;
  total_marks: number;
  marks_obtained: number;
  percentage: number | null;
  final_status: string;
  suspicious_event_count: number;
  evaluation_status: string;
  question_scores: QuestionScore[];
  strengths: string[];
  improvements: string[];
  created_at: string | null;
}

export interface EvaluationDetail {
  id: number;
  answer_id: number;
  semantic_score: number | null;
  concept_score: number | null;
  relevance_score: number | null;
  final_score: number | null;
  marks_awarded: number | null;
  max_marks: number | null;
  feedback: string | null;
  evaluation_metadata: Record<string, unknown> | null;
  overridden: boolean;
}

export interface AdminResultRow {
  attempt_id: number;
  candidate_id: number;
  candidate_name: string;
  candidate_email: string;
  exam_id: number;
  exam_title: string;
  marks_obtained: number | null;
  total_marks: number;
  percentage: number | null;
  final_status: string;
  suspicious_event_count: number;
  started_at: string;
  submitted_at: string | null;
  duration_seconds: number;
}

export interface AdminStats {
  total_exams: number;
  total_candidates: number;
  completed_attempts: number;
  average_score: number | null;
  suspicious_events: number;
  flagged_attempts: number;
}

export interface AdminEvaluationDetail {
  question_id: number;
  question_text: string;
  reference_answer: string;
  candidate_answer: string;
  answer_source: string;
  evaluation: EvaluationDetail | null;
}

export interface MonitoringEvent {
  id: number;
  attempt_id: number;
  event_type: string;
  confidence: number | null;
  timestamp: string;
  metadata: Record<string, unknown> | null;
}

export interface AdminAttemptDetail {
  attempt_id: number;
  candidate_name: string;
  candidate_email: string;
  exam_title: string;
  started_at: string;
  submitted_at: string | null;
  status: string;
  total_score: number | null;
  suspicious_event_count: number;
  evaluations: AdminEvaluationDetail[];
  monitoring_events: MonitoringEvent[];
}

export interface FrameStatus {
  analyzed: boolean;
  face_detected: boolean;
  face_count: number;
  confidence: number;
  alert: string | null;
  message: string;
}