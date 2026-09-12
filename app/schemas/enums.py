"""Enumerations defined by the public v1.0.0 contract."""

from enum import Enum


class TaskType(str, Enum):
    RESEARCH_INSIGHT = "research_insight"
    EXPERIMENT_DESIGN = "experiment_design"
    RESULT_VALIDATION = "result_validation"
    ACADEMIC_OUTPUT = "academic_output"
    PROJECT_REVIEW = "project_review"
    UNKNOWN = "unknown"


class ProjectStage(str, Enum):
    NEW = "new"
    LITERATURE_REVIEW = "literature_review"
    RESEARCH_POSITIONING = "research_positioning"
    EXPERIMENT_DESIGN = "experiment_design"
    EXPERIMENT_EXECUTION_EXTERNAL = "experiment_execution_external"
    RESULT_ANALYSIS = "result_analysis"
    CONCLUSION_VALIDATION = "conclusion_validation"
    ACADEMIC_OUTPUT = "academic_output"
    ARCHIVED = "archived"


class ResponseStatus(str, Enum):
    SUCCESS = "success"
    PARTIAL_SUCCESS = "partial_success"
    NEED_USER_INPUT = "need_user_input"
    FAILED = "failed"
    BLOCKED = "blocked"


class ObjectStatus(str, Enum):
    DRAFT = "draft"
    PROPOSED = "proposed"
    USER_CONFIRMED = "user_confirmed"
    EXPERT_CONFIRMED = "expert_confirmed"
    VALIDATED = "validated"
    PARTIALLY_SUPPORTED = "partially_supported"
    UNSUPPORTED = "unsupported"
    REJECTED = "rejected"
    SUPERSEDED = "superseded"
    ARCHIVED = "archived"


class ContentNature(str, Enum):
    DOCUMENT_FACT = "document_fact"
    CROSS_SOURCE_INFERENCE = "cross_source_inference"
    AGENT_SUGGESTION = "agent_suggestion"
    USER_CONFIRMATION = "user_confirmation"
    EXPERT_CONFIRMATION = "expert_confirmation"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


class EvidenceRelation(str, Enum):
    SUPPORTS = "supports"
    PARTIALLY_SUPPORTS = "partially_supports"
    CONTRADICTS = "contradicts"
    DOES_NOT_ADDRESS = "does_not_address"
    UNCERTAIN = "uncertain"


class EvidenceLevel(str, Enum):
    A_AUTHORITATIVE = "A_authoritative"
    B_PEER_REVIEWED = "B_peer_reviewed"
    C_PROJECT_MATERIAL = "C_project_material"
    D_UNVERIFIED = "D_unverified"


class ConfirmationStatus(str, Enum):
    NOT_REQUIRED = "not_required"
    PENDING_USER = "pending_user"
    USER_CONFIRMED = "user_confirmed"
    PENDING_EXPERT = "pending_expert"
    EXPERT_CONFIRMED = "expert_confirmed"
    REJECTED = "rejected"


class PrivacyLevel(str, Enum):
    PUBLIC = "public"
    INTERNAL = "internal"
    DEIDENTIFIED = "deidentified"
    SENSITIVE_REJECTED = "sensitive_rejected"


class MemoryUpdateOperation(str, Enum):
    APPEND = "append"
    UPDATE = "update"
    CHANGE_STATUS = "change_status"
    SUPERSEDE = "supersede"
    ARCHIVE = "archive"
    LINK = "link"


class ErrorCode(str, Enum):
    INVALID_REQUEST = "E100_INVALID_REQUEST"
    MISSING_REQUIRED_FIELD = "E101_MISSING_REQUIRED_FIELD"
    SCHEMA_VALIDATION_FAILED = "E102_SCHEMA_VALIDATION_FAILED"
    UNSUPPORTED_TASK_TYPE = "E103_UNSUPPORTED_TASK_TYPE"
    PROJECT_NOT_FOUND = "E200_PROJECT_NOT_FOUND"
    PROJECT_VERSION_CONFLICT = "E201_PROJECT_VERSION_CONFLICT"
    OBJECT_NOT_FOUND = "E202_OBJECT_NOT_FOUND"
    OBJECT_STATUS_NOT_ALLOWED = "E203_OBJECT_STATUS_NOT_ALLOWED"
    PROJECT_DELETE_BLOCKED = "E204_PROJECT_DELETE_BLOCKED"
    AGENT_UNAVAILABLE = "E300_AGENT_UNAVAILABLE"
    WORKFLOW_TIMEOUT = "E301_WORKFLOW_TIMEOUT"
    SUBFLOW_FAILED = "E302_SUBFLOW_FAILED"
    TOOL_FAILED = "E303_TOOL_FAILED"
    NO_RELEVANT_EVIDENCE = "E400_NO_RELEVANT_EVIDENCE"
    CITATION_VALIDATION_FAILED = "E401_CITATION_VALIDATION_FAILED"
    INSUFFICIENT_EVIDENCE = "E402_INSUFFICIENT_EVIDENCE"
    SENSITIVE_DATA_REJECTED = "E500_SENSITIVE_DATA_REJECTED"
    OUT_OF_SCOPE = "E501_OUT_OF_SCOPE"


class ArtifactType(str, Enum):
    LITERATURE_EVIDENCE_TABLE = "literature_evidence_table"
    METHOD_COMPARISON = "method_comparison"
    RESEARCH_STATUS_SUMMARY = "research_status_summary"
    RESEARCH_QUESTION_SET = "research_question_set"
    CANDIDATE_INNOVATION_SET = "candidate_innovation_set"
    EVIDENCE_CHAIN = "evidence_chain"
    RESEARCH_HYPOTHESIS_SET = "research_hypothesis_set"
    EXPERIMENT_MATRIX = "experiment_matrix"
    STATISTICAL_ANALYSIS_PLAN = "statistical_analysis_plan"
    IMPLEMENTATION_CHECKLIST = "implementation_checklist"
    RISK_REGISTER = "risk_register"
    RESULT_SUMMARY_TABLE = "result_summary_table"
    STATISTICAL_TEST_REPORT = "statistical_test_report"
    FIGURE = "figure"
    CONCLUSION_VALIDATION_REPORT = "conclusion_validation_report"
    SUPPLEMENTARY_EXPERIMENT_PLAN = "supplementary_experiment_plan"
    PAPER_OUTLINE = "paper_outline"
    SECTION_DRAFT = "section_draft"
    FIGURE_CAPTION = "figure_caption"
    TABLE_CAPTION = "table_caption"
    CITATION_AUDIT = "citation_audit"
    FAITHFULNESS_REPORT = "faithfulness_report"
    TERMINOLOGY_AUDIT = "terminology_audit"
    PROJECT_ARCHIVE = "project_archive"
