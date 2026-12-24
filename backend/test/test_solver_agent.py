from backend.schemas.solver_schema import ApproachSolution, EdgeCase, SolverOutput


def test_solver_output_uses_serialized_string_outputs():
    result = SolverOutput(
        approaches=[ApproachSolution(approach_tier="Optimal Solution", approach_name="Two pointers",
            code="return left, right", time_complexity="O(N)", space_complexity="O(1)")],
        edge_cases=[EdgeCase(Example_number=3, Input="nums = []", Output="[]", Explanation="Empty input.")],
    )
    assert isinstance(result.edge_cases[0].Output, str)
