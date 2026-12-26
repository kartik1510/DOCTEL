"""Planning Service.

Per Sprint 13 requirements for Planning Engine.
Implements goal decomposition, dependency resolution, and plan optimization.
Plans are deterministic and auditable.
"""

from __future__ import annotations

import hashlib
import json
import logging
import asyncio
import uuid
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Optional, List, Dict, Set, Tuple
from dataclasses import dataclass
from collections import defaultdict

from sqlalchemy import select, and_, or_
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.modules.agents.models import (
    ExecutionPlan, PlanStep, AgentTask, TaskStatus, StepStatus,
)
from docintel_api.modules.agents.schemas import (
    ExecutionPlanCreate, PlanStepCreate, PlanStepResponse,
)
from docintel_api.modules.mcp.services.tool_registry import ToolRegistryService as ToolRegistry
from docintel_api.modules.ai.llm_gateway import LLMGateway

logger = logging.getLogger(__name__)


@dataclass
class StepDependency:
    """Represents a dependency between steps."""
    step_index: int
    depends_on_step: int
    dependency_type: str = "sequential"  # sequential, parallel, conditional


@dataclass
class PlanConstraints:
    """Constraints for plan generation."""
    max_steps: int = 20
    max_parallel_steps: int = 5
    max_cost: Decimal = Decimal("100.00")
    max_duration_ms: int = 300000  # 5 minutes
    allowed_tools: Optional[List[str]] = None
    require_approval_for: List[str] = None  # tool categories


class PlanningService:
    """Planning service for goal decomposition and execution plan generation."""
    
    def __init__(
        self,
        db: AsyncSession,
        llm_gateway: LLMGateway,
        tool_registry: ToolRegistry,
    ) -> None:
        """Initialize planning service."""
        self.db = db
        self.llm_gateway = llm_gateway
        self.tool_registry = tool_registry
    
    async def create_execution_plan(
        self,
        org_id: str,
        goal: str,
        user_context: Dict[str, Any],
        constraints: Optional[PlanConstraints] = None,
    ) -> ExecutionPlan:
        """Create an execution plan for a given goal.
        
        Args:
            org_id: Organization ID
            goal: User's goal description
            user_context: Additional context about the user and request
            constraints: Optional planning constraints
            
        Returns:
            Created execution plan
        """
        logger.info(f"Creating execution plan for goal: {goal[:100]}...")
        
        # Get available tools
        available_tools = await self.tool_registry.get_available_tools(org_id)
        
        # Decompose goal into steps using LLM
        steps_decomposition = await self._decompose_goal(
            goal, user_context, available_tools, constraints
        )
        
        # Build execution plan
        plan_data = self._build_plan_data(
            org_id, goal, steps_decomposition, constraints
        )
        
        # Create execution plan record
        execution_plan = ExecutionPlan(**plan_data)
        self.db.add(execution_plan)
        await self.db.flush()
        
        # Create plan steps
        steps = await self._create_plan_steps(
            execution_plan.id, steps_decomposition
        )
        
        # Update plan with calculated metrics
        execution_plan.total_steps = len(steps)
        execution_plan.estimated_cost = sum(
            step.estimated_cost for step in steps
        )
        execution_plan.estimated_duration_ms = sum(
            step.estimated_duration_ms for step in steps
        )
        execution_plan.required_approvals = sum(
            1 for step in steps if self._requires_approval(step)
        )
        
        await self.db.commit()
        await self.db.refresh(execution_plan)
        
        logger.info(
            f"Created execution plan {execution_plan.id} with "
            f"{len(steps)} steps, estimated cost: {execution_plan.estimated_cost}"
        )
        
        return execution_plan
    
    async def _decompose_goal(
        self,
        goal: str,
        user_context: Dict[str, Any],
        available_tools: List[Dict[str, Any]],
        constraints: Optional[PlanConstraints] = None,
    ) -> List[Dict[str, Any]]:
        """Decompose goal into execution steps using LLM.
        
        Args:
            goal: User's goal
            user_context: Additional context
            available_tools: Available tools for execution
            constraints: Planning constraints
            
        Returns:
            List of step definitions
        """
        # Prepare prompt for LLM
        tool_descriptions = self._prepare_tool_descriptions(available_tools)
        
        prompt = self._build_decomposition_prompt(
            goal, user_context, tool_descriptions, constraints
        )
        
        # Call LLM for goal decomposition
        response = await self.llm_gateway.complete(
            messages=[
                {
                    "role": "system",
                    "content": "You are an expert at decomposing complex goals into executable steps for an AI agent."
                },
                {
                    "role": "user", 
                    "content": prompt
                }
            ],
            model="gpt-4",  # Use high-quality model for planning
            temperature=0.3,  # Lower temperature for deterministic results
            max_tokens=2000,
        )
        
        # Parse LLM response into steps
        steps = self._parse_steps_response(response.content, available_tools)
        
        # Validate and optimize steps
        steps = await self._validate_and_optimize_steps(
            steps, available_tools, constraints
        )
        
        return steps
    
    def _prepare_tool_descriptions(self, tools: List[Dict[str, Any]]) -> str:
        """Prepare tool descriptions for LLM prompt."""
        descriptions = []
        for tool in tools:
            desc = f"""
            - {tool.get('name')}: {tool.get('description')}
              Category: {tool.get('category')}
              Operations: {', '.join(tool.get('operations', []))}
              Input schema: {json.dumps(tool.get('input_schema', {}), indent=2)}
            """
            descriptions.append(desc)
        return "\n".join(descriptions)
    
    def _build_decomposition_prompt(
        self,
        goal: str,
        user_context: Dict[str, Any],
        tool_descriptions: str,
        constraints: Optional[PlanConstraints] = None,
    ) -> str:
        """Build the prompt for goal decomposition."""
        constraints_text = ""
        if constraints:
            constraints_text = f"""
            Constraints:
            - Maximum steps: {constraints.max_steps}
            - Maximum cost: ${constraints.max_cost}
            - Maximum duration: {constraints.max_duration_ms}ms
            """
            if constraints.allowed_tools:
                constraints_text += f"- Allowed tools: {', '.join(constraints.allowed_tools)}"
        
        prompt = f"""
        Goal: {goal}
        
        User Context: {json.dumps(user_context, indent=2)}
        
        Available Tools:
        {tool_descriptions}
        
        {constraints_text}
        
        Please decompose this goal into a sequence of executable steps. Each step should:
        1. Specify which tool to use (or 'thinking' for reasoning)
        2. Describe the action clearly
        3. Provide the reasoning for this step
        4. Specify input parameters (with placeholders if needed)
        5. List dependencies on previous steps by index (0-based)
        6. Estimate execution time in milliseconds
        7. Estimate cost in dollars
        
        Format your response as a JSON array of steps:
        [
            {{
                "step_index": 0,
                "action_type": "tool_call",
                "tool_name": "tool_name",
                "operation": "operation_name", 
                "description": "What this step does",
                "reasoning": "Why this step is necessary",
                "input_data": {{}},
                "depends_on_steps": [],
                "estimated_duration_ms": 1000,
                "estimated_cost": 0.01
            }}
        ]
        
        Ensure the plan is:
- Complete: Covers all aspects of the goal
- Efficient: Minimizes redundant steps
- Safe: Tools are used appropriately
- Executable: All inputs can be satisfied
        """
        return prompt
    
    def _parse_steps_response(
        self,
        response: str,
        available_tools: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """Parse LLM response into step definitions."""
        try:
            # Try to extract JSON from response
            json_start = response.find('[')
            json_end = response.rfind(']') + 1
            if json_start == -1 or json_end == 0:
                raise ValueError("No JSON array found in response")
            
            json_str = response[json_start:json_end]
            steps_data = json.loads(json_str)
            
            # Validate and enrich steps
            validated_steps = []
            for step_data in steps_data:
                # Find matching tool
                tool = self._find_tool(step_data.get('tool_name'), available_tools)
                
                validated_step = {
                    'step_index': step_data.get('step_index'),
                    'action_type': step_data.get('action_type', 'tool_call'),
                    'tool_name': step_data.get('tool_name'),
                    'tool_id': tool.get('id') if tool else None,
                    'operation': step_data.get('operation'),
                    'description': step_data.get('description'),
                    'reasoning': step_data.get('reasoning'),
                    'input_data': step_data.get('input_data', {}),
                    'depends_on_steps': step_data.get('depends_on_steps', []),
                    'estimated_duration_ms': step_data.get('estimated_duration_ms', 1000),
                    'estimated_cost': Decimal(str(step_data.get('estimated_cost', 0.01))),
                    'tool_category': tool.get('category') if tool else 'unknown',
                }
                validated_steps.append(validated_step)
            
            return validated_steps
            
        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse steps response: {e}")
            raise ValueError(f"Invalid JSON in LLM response: {e}")
        except Exception as e:
            logger.error(f"Error parsing steps response: {e}")
            raise ValueError(f"Failed to parse steps: {e}")
    
    def _find_tool(
        self,
        tool_name: str,
        available_tools: List[Dict[str, Any]]
    ) -> Optional[Dict[str, Any]]:
        """Find tool by name in available tools."""
        for tool in available_tools:
            if tool.get('name') == tool_name:
                return tool
        return None
    
    async def _validate_and_optimize_steps(
        self,
        steps: List[Dict[str, Any]],
        available_tools: List[Dict[str, Any]],
        constraints: Optional[PlanConstraints] = None,
    ) -> List[Dict[str, Any]]:
        """Validate and optimize the execution plan."""
        if not steps:
            raise ValueError("Plan must contain at least one step")
        
        # Validate step indices
        for step in steps:
            if step['step_index'] < 0 or step['step_index'] >= len(steps):
                raise ValueError(f"Invalid step index: {step['step_index']}")
        
        # Validate dependencies
        for step in steps:
            for dep_idx in step['depends_on_steps']:
                if dep_idx < 0 or dep_idx >= step['step_index']:
                    raise ValueError(
                        f"Step {step['step_index']} has invalid dependency on step {dep_idx}"
                    )
        
        # Validate tool availability
        for step in steps:
            if step['action_type'] == 'tool_call':
                tool = self._find_tool(step['tool_name'], available_tools)
                if not tool:
                    raise ValueError(f"Tool not available: {step['tool_name']}")
        
        # Check constraints
        if constraints:
            if len(steps) > constraints.max_steps:
                raise ValueError(
                    f"Plan exceeds maximum steps: {len(steps)} > {constraints.max_steps}"
                )
            
            total_cost = sum(step['estimated_cost'] for step in steps)
            if total_cost > constraints.max_cost:
                raise ValueError(
                    f"Plan exceeds maximum cost: ${total_cost} > ${constraints.max_cost}"
                )
            
            total_duration = sum(step['estimated_duration_ms'] for step in steps)
            if total_duration > constraints.max_duration_ms:
                raise ValueError(
                    f"Plan exceeds maximum duration: {total_duration}ms > {constraints.max_duration_ms}ms"
                )
        
        # Optimize for parallel execution
        steps = self._optimize_for_parallelism(steps)
        
        return steps
    
    def _optimize_for_parallelism(self, steps: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Optimize the plan for parallel execution where possible."""
        # Build dependency graph
        dependency_graph = self._build_dependency_graph(steps)
        
        # Identify parallel execution opportunities
        ready_steps = set()
        for i, step in enumerate(steps):
            if not step['depends_on_steps']:
                ready_steps.add(i)
        
        # Reorganize steps for better parallelism
        optimized_steps = []
        visited = set()
        
        while len(optimized_steps) < len(steps):
            # Find steps that can be executed in parallel
            batch = list(ready_steps - visited)
            batch.sort()  # Execute in order within batch
            
            for step_idx in batch:
                optimized_steps.append(steps[step_idx])
                visited.add(step_idx)
                
                # Check if dependent steps are now ready
                for i, step in enumerate(steps):
                    if i not in visited:
                        dependencies_met = all(
                            dep in visited for dep in step['depends_on_steps']
                        )
                        if dependencies_met:
                            ready_steps.add(i)
        
        return optimized_steps
    
    def _build_dependency_graph(self, steps: List[Dict[str, Any]]) -> Dict[int, Set[int]]:
        """Build dependency graph from steps."""
        graph = defaultdict(set)
        for step in steps:
            step_idx = step['step_index']
            for dep_idx in step['depends_on_steps']:
                graph[dep_idx].add(step_idx)
        return dict(graph)
    
    def _build_plan_data(
        self,
        org_id: str,
        goal: str,
        steps_decomposition: List[Dict[str, Any]],
        constraints: Optional[PlanConstraints] = None,
    ) -> Dict[str, Any]:
        """Build execution plan data."""
        # Create plan hash for determinism
        plan_content = json.dumps({
            'goal': goal,
            'steps': steps_decomposition,
            'constraints': constraints.__dict__ if constraints else None,
        }, sort_keys=True)
        plan_hash = hashlib.sha256(plan_content.encode()).hexdigest()
        
        return {
            'org_id': org_id,
            'goal': goal,
            'reasoning': f"Decomposed goal into {len(steps_decomposition)} steps",
            'total_steps': len(steps_decomposition),
            'estimated_duration_ms': 0,  # Will be calculated after steps are created
            'estimated_cost': Decimal("0.00"),  # Will be calculated after steps are created
            'required_approvals': 0,  # Will be calculated after steps are created
            'plan_hash': plan_hash,
            'llm_model': 'gpt-4',
            'llm_tokens_used': 0,
            'metadata': {
                'constraints': constraints.__dict__ if constraints else None,
            }
        }
    
    async def _create_plan_steps(
        self,
        execution_plan_id: str,
        steps_decomposition: List[Dict[str, Any]]
    ) -> List[PlanStep]:
        """Create plan steps in database."""
        steps = []
        for step_data in steps_decomposition:
            step = PlanStep(
                execution_plan_id=execution_plan_id,
                step_index=step_data['step_index'],
                action_type=step_data['action_type'],
                tool_id=step_data.get('tool_id'),
                tool_name=step_data.get('tool_name'),
                operation=step_data.get('operation'),
                description=step_data['description'],
                reasoning=step_data['reasoning'],
                input_data=step_data['input_data'],
                depends_on_steps=step_data['depends_on_steps'],
                estimated_duration_ms=step_data['estimated_duration_ms'],
                estimated_cost=step_data['estimated_cost'],
                metadata={
                    'tool_category': step_data.get('tool_category'),
                }
            )
            self.db.add(step)
            steps.append(step)
        
        await self.db.flush()
        return steps
    
    def _requires_approval(self, step: PlanStep) -> bool:
        """Check if a step requires approval."""
        # Read-only tools don't require approval
        if step.action_type == 'thinking':
            return False
        
        # Write operations require approval
        if step.operation and any(word in step.operation.lower() 
                                  for word in ['create', 'update', 'delete', 'write', 'modify']):
            return True
        
        return False
    
    async def get_execution_plan(
        self,
        plan_id: str,
        org_id: str,
    ) -> Optional[ExecutionPlan]:
        """Get execution plan by ID."""
        result = await self.db.execute(
            select(ExecutionPlan).where(
                and_(
                    ExecutionPlan.id == plan_id,
                    ExecutionPlan.org_id == org_id,
                )
            )
        )
        return result.scalar_one_or_none()
    
    async def get_plan_steps(
        self,
        plan_id: str,
        org_id: str,
    ) -> List[PlanStep]:
        """Get all steps for an execution plan."""
        # Verify plan belongs to org
        plan = await self.get_execution_plan(plan_id, org_id)
        if not plan:
            return []
        
        result = await self.db.execute(
            select(PlanStep)
            .where(PlanStep.execution_plan_id == plan_id)
            .order_by(PlanStep.step_index)
        )
        return result.scalars().all()
    
    async def validate_plan_executability(
        self,
        plan_id: str,
        org_id: str,
    ) -> Tuple[bool, List[str]]:
        """Validate that a plan can be executed.
        
        Returns:
            Tuple of (is_valid, list of validation errors)
        """
        errors = []
        
        plan = await self.get_execution_plan(plan_id, org_id)
        if not plan:
            errors.append(f"Plan {plan_id} not found")
            return False, errors
        
        steps = await self.get_plan_steps(plan_id, org_id)
        if not steps:
            errors.append("Plan has no steps")
            return False, errors
        
        # Check all steps are in valid state
        for step in steps:
            if step.status not in [StepStatus.PENDING, StepStatus.READY]:
                errors.append(f"Step {step.step_index} is not ready for execution: {step.status}")
        
        # Check dependency constraints
        for step in steps:
            for dep_idx in step.depends_on_steps:
                dep_step = next((s for s in steps if s.step_index == dep_idx), None)
                if not dep_step:
                    errors.append(f"Step {step.step_index} depends on non-existent step {dep_idx}")
                elif dep_step.status != StepStatus.COMPLETED:
                    errors.append(f"Step {step.step_index} dependency {dep_idx} not completed")
        
        return len(errors) == 0, errors
    
    async def update_step_status(
        self,
        step_id: str,
        status: StepStatus,
        output_data: Optional[Dict[str, Any]] = None,
        error: Optional[str] = None,
        org_id: Optional[str] = None,
    ) -> Optional[PlanStep]:
        """Update step execution status.

        ``org_id`` is required for any request-serving caller. Without it the
        function would happily mutate a PlanStep belonging to a different
        organization — a write-side IDOR, since the caller can also rewrite
        ``output_data`` (the tool result the next LLM turn will see).
        """
        stmt = select(PlanStep).where(PlanStep.id == step_id)
        if org_id is not None:
            stmt = stmt.where(PlanStep.org_id == uuid.UUID(org_id))
        result = await self.db.execute(stmt)
        step = result.scalar_one_or_none()
        
        if not step:
            return None
        
        step.status = status
        
        if output_data:
            step.output_data = output_data
        
        if error:
            step.error = error
        
        if status == StepStatus.RUNNING:
            step.started_at = datetime.utcnow()
        elif status in [StepStatus.COMPLETED, StepStatus.FAILED, StepStatus.CANCELLED]:
            step.completed_at = datetime.utcnow()
            if step.started_at:
                step.duration_ms = int(
                    (step.completed_at - step.started_at).total_seconds() * 1000
                )
        
        await self.db.commit()
        await self.db.refresh(step)
        
        return step
    
    async def get_next_ready_steps(
        self,
        plan_id: str,
        org_id: str,
    ) -> List[PlanStep]:
        """Get the next steps ready for execution."""
        steps = await self.get_plan_steps(plan_id, org_id)
        ready_steps = []
        
        for step in steps:
            if step.status != StepStatus.PENDING:
                continue
            
            # Check if dependencies are met
            dependencies_met = True
            for dep_idx in step.depends_on_steps:
                dep_step = next((s for s in steps if s.step_index == dep_idx), None)
                if not dep_step or dep_step.status != StepStatus.COMPLETED:
                    dependencies_met = False
                    break
            
            if dependencies_met:
                ready_steps.append(step)
        
        return ready_steps