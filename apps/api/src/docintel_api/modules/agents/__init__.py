"""Enterprise AI Agent Framework.

Per Sprint 13 requirements for Enterprise AI Agent Framework.
Provides controlled, policy-driven agent runtime with planning, tool selection,
human approval, execution history, and comprehensive security.

Key features:
- Planning Engine with goal decomposition and dependency resolution
- MCP Tool Integration with permission-aware selection
- Human Approval Workflow with policy-based requirements
- Session-scoped Memory Management
- Task Execution Engine with retry and failure recovery
- Comprehensive Execution History with replay capabilities
- Policy Enforcement for security, rate limits, and safety
- Metrics Tracking for performance and cost analytics
"""

from __future__ import annotations

__version__ = "1.0.0"