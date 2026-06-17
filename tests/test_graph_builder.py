import pytest

from smart_trigger.graph_builder import build_reverse_graph, find_affected_tests


def test_build_reverse_graph():
    """Test inversion of the import map."""
    import_map = {
        "src/a.py": {"src/b.py", "src/c.py"},
        "src/b.py": {"src/c.py"},
        "src/c.py": set(),
        "tests/test_a.py": {"src/a.py"},
    }
    
    graph = build_reverse_graph(import_map)
    
    # All nodes must exist in the reverse graph
    assert "src/a.py" in graph
    assert "src/b.py" in graph
    assert "src/c.py" in graph
    assert "tests/test_a.py" in graph
    
    # Check reversed edges
    # a imports b, c -> b affects a, c affects a
    assert "src/a.py" in graph["src/b.py"]
    assert "src/a.py" in graph["src/c.py"]
    # b imports c -> c affects b
    assert "src/b.py" in graph["src/c.py"]
    # test_a imports a -> a affects test_a
    assert "tests/test_a.py" in graph["src/a.py"]
    # test_a is not imported by anything
    assert len(graph["tests/test_a.py"]) == 0


def test_find_affected_tests_with_cycle():
    """Test BFS traversal on a graph with circular dependencies and deep nesting."""
    # Reverse dependency graph: X -> Y means "if X changes, Y is affected"
    graph = {
        "src/a.py": {"src/c.py", "tests/test_a.py"},
        "src/c.py": {"src/b.py"},
        "src/b.py": {"src/a.py", "tests/b_test.py"}, # Cycle: a->c->b->a
        "tests/test_a.py": set(),
        "tests/b_test.py": set(),
        "src/unrelated.py": {"tests/test_unrelated.py"},
        "tests/test_unrelated.py": set()
    }
    
    # If a.py changes, it affects c.py and test_a.py. 
    # c.py affects b.py. 
    # b.py affects a.py (cycle handled by visited set) and b_test.py.
    # Total affected tests: test_a.py, b_test.py
    changed = ["src/a.py"]
    affected_tests = find_affected_tests(changed, graph)
    
    assert len(affected_tests) == 2
    assert "tests/test_a.py" in affected_tests
    assert "tests/b_test.py" in affected_tests
    assert "tests/test_unrelated.py" not in affected_tests


def test_find_affected_tests_include_changed_tests():
    """Test that a directly modified test file is included in the output."""
    graph = {
        "src/a.py": {"tests/test_a.py"},
        "tests/test_a.py": set(),
        "tests/test_standalone.py": set()
    }
    
    changed = ["tests/test_standalone.py"]
    
    # include_changed_tests=True by default
    affected_tests = find_affected_tests(changed, graph)
    
    assert len(affected_tests) == 1
    assert "tests/test_standalone.py" in affected_tests
