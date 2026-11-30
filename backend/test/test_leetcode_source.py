from backend.services.leetcode_source import fetch_problem

problem = fetch_problem(1352, "java")
print(problem)
print(problem.items())