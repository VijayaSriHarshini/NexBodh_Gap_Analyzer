"""Realistic engineering curriculum and ML baseline seed data for Edvanta."""

from __future__ import annotations

import os
import random
from datetime import date, timedelta
from typing import Dict, List, Tuple

from .auth import hash_password
from .database import db_session, init_db

SUBJECTS: List[Tuple[str, str, str, str, int, str]] = [
    (
        "CS301",
        "DSA",
        "Data Structures & Algorithms",
        "CSE",
        4,
        "Algorithmic thinking, asymptotic analysis, trees, graphs, and dynamic programming.",
    ),
    (
        "CS302",
        "OS",
        "Operating Systems",
        "CSE",
        4,
        "CPU scheduling, concurrency, deadlocks, memory management, and file systems.",
    ),
    (
        "CS303",
        "DBMS",
        "Database Management Systems",
        "CSE",
        4,
        "Relational algebra, SQL, normalization, transactions, and B+ tree indexing.",
    ),
    (
        "CS304",
        "CN",
        "Computer Networks",
        "IT",
        3,
        "Layered protocols, IPv4 subnetting, routing algorithms, TCP congestion control, and DNS/HTTP.",
    ),
    (
        "MA301",
        "DM",
        "Discrete Mathematics",
        "CSE",
        3,
        "Logic, sets, combinatorics, graph theory, and recurrence relations for computing.",
    ),
    (
        "EC301",
        "DLD",
        "Digital Logic & Electronics",
        "ECE",
        3,
        "Boolean algebra, K-map minimization, combinational and sequential digital circuits.",
    ),
]

# (subject_code, topic_name, difficulty_level, prerequisites, key_concepts)
TOPICS: List[Tuple[str, str, int, str, str]] = [
    ("CS301", "Arrays & Hashing", 1, "Programming Basics", "two pointers, prefix sums, hash tables, collision handling, O(1) lookup"),
    ("CS301", "Recursion & Backtracking", 2, "Arrays & Hashing", "base case, call stack, recursion tree, pruning, subsets, permutations"),
    ("CS301", "Trees & BST Traversals", 2, "Recursion & Backtracking", "inorder, preorder, postorder, level order, BST invariant, AVL rotations, height"),
    ("CS301", "Graph Algorithms & Shortest Paths", 3, "Trees & BST Traversals", "BFS, DFS, Dijkstra, Bellman-Ford, topological sort, MST, Kruskal, Prim"),
    ("CS301", "Dynamic Programming", 3, "Recursion & Backtracking", "memoization, tabulation, optimal substructure, overlapping subproblems, knapsack, LCS"),
    ("CS302", "CPU Scheduling Algorithms", 1, "Computer Organization", "FCFS, SJF, Round Robin, priority scheduling, turnaround time, waiting time, Gantt chart"),
    ("CS302", "Process Synchronization & Deadlocks", 2, "CPU Scheduling Algorithms", "critical section, mutex, semaphores, producer-consumer, Banker's algorithm, Coffman conditions"),
    ("CS302", "Memory Management & Paging", 2, "CPU Scheduling Algorithms", "contiguous allocation, fragmentation, page tables, TLB, effective memory access time, segmentation"),
    ("CS302", "Virtual Memory & Page Replacement", 3, "Memory Management & Paging", "demand paging, page faults, FIFO, LRU, Optimal replacement, Belady's anomaly, thrashing"),
    ("CS302", "File Systems & Disk Scheduling", 2, "Memory Management & Paging", "inodes, directory structures, SSTF, SCAN, C-SCAN, LOOK, seek time"),
    ("CS303", "ER Modeling & Relational Algebra", 1, "Discrete Mathematics", "entities, cardinality, weak entities, selection, projection, division, relational schema"),
    ("CS303", "SQL Queries & Joins", 1, "ER Modeling & Relational Algebra", "GROUP BY, HAVING, INNER/LEFT JOIN, correlated subqueries, window functions, aggregation"),
    ("CS303", "Functional Dependencies & Normalization", 2, "ER Modeling & Relational Algebra", "closure, candidate keys, 1NF, 2NF, 3NF, BCNF, lossless join, dependency preservation"),
    ("CS303", "Transactions & Concurrency Control", 3, "SQL Queries & Joins", "ACID, conflict serializability, precedence graph, 2PL, timestamp ordering, recoverability"),
    ("CS303", "Indexing & B+ Trees", 3, "Functional Dependencies & Normalization", "dense/sparse index, B-tree vs B+ tree, block factor, fan-out, search cost"),
    ("CS304", "OSI & TCP/IP Reference Models", 1, "Digital Logic", "encapsulation, PDU, layer responsibilities, physical, data link, transport, application"),
    ("CS304", "IPv4 Addressing & Subnetting", 2, "OSI & TCP/IP Reference Models", "CIDR, subnet mask, host range, VLSM, broadcast address, supernetting"),
    ("CS304", "Routing Protocols (RIP/OSPF/BGP)", 2, "IPv4 Addressing & Subnetting", "distance vector, link state, count-to-infinity, split horizon, Dijkstra, autonomous systems"),
    ("CS304", "TCP Flow & Congestion Control", 3, "OSI & TCP/IP Reference Models", "three-way handshake, sliding window, slow start, AIMD, congestion window, cwnd"),
    ("CS304", "DNS, HTTP & Application Layer", 1, "OSI & TCP/IP Reference Models", "recursive vs iterative DNS, HTTP/2, status codes, persistent connections, SMTP"),
    ("MA301", "Propositional & Predicate Logic", 1, "High School Algebra", "truth tables, tautology, modus ponens, quantifiers, De Morgan's laws, equivalences"),
    ("MA301", "Set Theory & Relations", 1, "Propositional & Predicate Logic", "equivalence relations, partial orders, Hasse diagrams, functions, bijection"),
    ("MA301", "Combinatorics & Pigeonhole Principle", 2, "Set Theory & Relations", "permutations, combinations, inclusion-exclusion, binomial theorem, pigeonhole principle"),
    ("MA301", "Graph Theory & Connectivity", 2, "Set Theory & Relations", "Eulerian path, Hamiltonian cycle, planar graphs, graph coloring, chromatic number, isomorphism"),
    ("MA301", "Recurrence Relations & Generating Functions", 3, "Combinatorics & Pigeonhole Principle", "characteristic equation, homogeneous linear recurrence, Master theorem, generating functions"),
    ("EC301", "Boolean Algebra & Logic Gates", 1, "Number Systems", "De Morgan, NAND/NOR universality, canonical SOP, POS, minterms, maxterms"),
    ("EC301", "Karnaugh Maps & Minimization", 2, "Boolean Algebra & Logic Gates", "K-map grouping, don't care conditions, prime implicants, essential prime implicants"),
    ("EC301", "Combinational Circuits (MUX/Adders)", 2, "Karnaugh Maps & Minimization", "half/full adder, ripple carry, multiplexer, demultiplexer, encoder, decoder"),
    ("EC301", "Sequential Circuits & Flip-Flops", 3, "Combinational Circuits (MUX/Adders)", "SR, JK, D, T flip-flops, excitation tables, state diagrams, synchronous counters, FSM"),
]

# Curated engineering learning resources mapped to topics
RESOURCES: List[Tuple[str, str, str, str, str, str, int, str, str, str]] = [
    # (subject_code, topic_name, title, provider, resource_type, difficulty, duration_mins, url, tags, summary)
    ("CS301", "Arrays & Hashing", "Hash Tables & Prefix Sums Deep Dive", "NeetCode Academy", "Video Lecture", "Foundational", 28, "https://neetcode.io/roadmap", "arrays hashing prefix sum lookup frequency map time complexity", "Visual walkthrough of hash maps, sliding windows, and O(n) array patterns with practice examples."),
    ("CS301", "Arrays & Hashing", "Interactive Array & Hash Table Visualizer", "VisuAlgo", "Interactive Lab", "Foundational", 25, "https://visualgo.net/en/hashtable", "hash table linear probing chaining collision visualization interactive", "Step through hashing collisions, load factors, and probing strategies live in your browser."),
    ("CS301", "Recursion & Backtracking", "Visualizing Recursion Trees & Backtracking", "MIT OpenCourseWare", "Video Lecture", "Intermediate", 42, "https://ocw.mit.edu/courses/6-006-introduction-to-algorithms-spring-2020/", "recursion call stack backtracking pruning subsets permutations trees", "Build intuition for drawing recursion trees, analyzing stack depth, and pruning invalid branches early."),
    ("CS301", "Recursion & Backtracking", "Backtracking Patterns Workbook", "CP-Algorithms", "Study Guide", "Intermediate", 35, "https://cp-algorithms.com/", "backtracking n-queens subsets combination sum recursion guide", "Structured templates for solving constraint-satisfaction and combinatorial search problems."),
    ("CS301", "Trees & BST Traversals", "Binary Search Trees & Traversals Lab", "VisuAlgo", "Interactive Lab", "Intermediate", 30, "https://visualgo.net/en/bst", "binary search tree inorder preorder postorder level order AVL rotations", "Animate BST insertions, deletions, traversals, and self-balancing rotations step by step."),
    ("CS301", "Trees & BST Traversals", "NPTEL Lecture: Binary Trees & Heaps", "NPTEL (IIT Delhi)", "Video Lecture", "Intermediate", 50, "https://nptel.ac.in/courses/106102064", "trees BST traversal recursion height diameter heap priority queue", "Classic engineering lecture covering recursive vs iterative traversals and tree height proofs."),
    ("CS301", "Graph Algorithms & Shortest Paths", "Dijkstra, Bellman-Ford & MST Visually Explained", "William Fiset", "Video Lecture", "Advanced", 45, "https://visualgo.net/en/sssp", "graphs shortest path Dijkstra Bellman-Ford BFS DFS MST Kruskal Prim", "Step-by-step trace of relaxation steps, negative cycle detection, and greedy MST proofs."),
    ("CS301", "Graph Algorithms & Shortest Paths", "Shortest Path & Topological Sort Problem Set", "CSES Problem Set", "Practice Set", "Advanced", 60, "https://cses.fi/problemset/list/", "graph theory BFS DFS Dijkstra topological sort shortest paths practice", "Curated competitive and interview-grade graph problems progressing from BFS to negative cycles."),
    ("CS301", "Dynamic Programming", "MIT 6.006: Dynamic Programming from Zero to Knapsack", "MIT OpenCourseWare", "Video Lecture", "Foundational", 48, "https://ocw.mit.edu/courses/6-006-introduction-to-algorithms-spring-2020/", "dynamic programming memoization tabulation SRTBOT knapsack Fibonacci LCS", "Transforms intimidating DP problems into a repeatable 6-step framework: state, recurrence, base case."),
    ("CS301", "Dynamic Programming", "DP State Transition Mastery Guide", "AtCoder Educational DP", "Practice Set", "Intermediate", 55, "https://atcoder.jp/contests/dp", "dynamic programming 1D 2D DP knapsack LCS edit distance transitions", "Hands-on sequence of classic DP states designed to eliminate guessing recurrence relations."),
    ("CS301", "Dynamic Programming", "Dynamic Programming Patterns & Optimization", "GeeksforGeeks", "Study Guide", "Advanced", 40, "https://www.geeksforgeeks.org/dynamic-programming/", "dynamic programming space optimization bitmask DP memoization bottom-up", "Covers space compression, reconstructing optimal solutions, and common exam pitfalls."),

    ("CS302", "CPU Scheduling Algorithms", "Interactive CPU Scheduler & Gantt Chart Lab", "OS Lab Simulator", "Interactive Lab", "Foundational", 25, "https://www.geeksforgeeks.org/cpu-scheduling-in-operating-systems/", "CPU scheduling FCFS SJF SRTF round robin Gantt chart turnaround waiting time", "Compare turnaround and waiting times side by side across FCFS, SJF, Priority, and Round Robin."),
    ("CS302", "CPU Scheduling Algorithms", "NPTEL: CPU Scheduling Numerical Problems", "NPTEL (IIT Kharagpur)", "Video Lecture", "Foundational", 35, "https://nptel.ac.in/courses/106105214", "CPU scheduling quantum response time preemption numericals GATE", "Walkthrough of exam-style scheduling numericals including arrival times and context switch overhead."),
    ("CS302", "Process Synchronization & Deadlocks", "Semaphores, Mutexes & Banker's Algorithm Guide", "OSTEP (Three Easy Pieces)", "Textbook Chapter", "Intermediate", 45, "https://pages.cs.wisc.edu/~remzi/OSTEP/", "synchronization semaphores mutex deadlocks Banker's algorithm critical section Coffman", "Clear, readable chapter explaining race conditions, producer-consumer, and deadlock avoidance."),
    ("CS302", "Process Synchronization & Deadlocks", "Deadlock Detection & Banker's Practice Set", "Gate Vidyalay", "Practice Set", "Intermediate", 30, "https://www.gatevidyalay.com/bankers-algorithm-deadlock-avoidance/", "deadlock safe sequence Banker's algorithm resource allocation graph", "Worked safety-algorithm matrices and resource request validation exercises."),
    ("CS302", "Memory Management & Paging", "Paging, TLB & Multi-Level Page Tables", "OSTEP (Three Easy Pieces)", "Textbook Chapter", "Intermediate", 40, "https://pages.cs.wisc.edu/~remzi/OSTEP/", "paging TLB EMAT logical physical address translation page table size", "Master address translation formulas, TLB hit ratios, and page table memory overhead calculations."),
    ("CS302", "Memory Management & Paging", "Memory Allocation & Fragmentation Exercises", "GeeksforGeeks", "Study Guide", "Foundational", 30, "https://www.geeksforgeeks.org/memory-management-in-operating-system/", "internal external fragmentation first fit best fit worst fit segmentation", "Quick comparisons and solved numericals on dynamic partitioning and effective access time."),
    ("CS302", "Virtual Memory & Page Replacement", "Page Replacement Simulator (FIFO, LRU, Optimal)", "VisuLab OS", "Interactive Lab", "Intermediate", 25, "https://www.geeksforgeeks.org/page-replacement-algorithms-in-operating-systems/", "virtual memory page fault FIFO LRU Optimal Belady's anomaly thrashing frames", "Trace reference strings across frame counts to spot page faults and Belady's anomaly immediately."),
    ("CS302", "Virtual Memory & Page Replacement", "NPTEL: Demand Paging & Thrashing", "NPTEL (IIT Madras)", "Video Lecture", "Advanced", 45, "https://nptel.ac.in/courses/106106144", "virtual memory demand paging working set thrashing page fault service time", "Connects hardware page faults to OS working-set models and effective access time penalties."),
    ("CS302", "File Systems & Disk Scheduling", "Disk Arm Scheduling: SSTF, SCAN & C-SCAN", "Gate Vidyalay", "Study Guide", "Intermediate", 28, "https://www.gatevidyalay.com/disk-scheduling-algorithms/", "disk scheduling seek time FCFS SSTF SCAN C-SCAN LOOK C-LOOK inodes", "Visual head-movement diagrams with exact cylinder seek-time summation examples."),

    ("CS303", "ER Modeling & Relational Algebra", "Relational Algebra Operators & ER-to-Schema Rules", "CMU Database Group", "Video Lecture", "Foundational", 40, "https://15445.courses.cs.cmu.edu/", "ER diagram cardinality relational algebra selection projection join division", "Translate business requirements cleanly into ER diagrams and lossless relational tables."),
    ("CS303", "SQL Queries & Joins", "Interactive SQL Joins & Subquery Sandbox", "SQLBolt", "Interactive Lab", "Foundational", 35, "https://sqlbolt.com/", "SQL SELECT JOIN GROUP BY HAVING correlated subquery aggregation", "Hands-on interactive SQL lessons that test joins, grouping, and filtering right in the browser."),
    ("CS303", "SQL Queries & Joins", "Advanced SQL Window Functions Practice", "PostgreSQL Tutorial", "Practice Set", "Intermediate", 40, "https://www.postgresqltutorial.com/postgresql-window-function/", "SQL window functions RANK DENSE_RANK PARTITION BY CTE subqueries", "Real engineering query scenarios using CTEs, outer joins, and analytic window functions."),
    ("CS303", "Functional Dependencies & Normalization", "Normalization Step-by-Step: 1NF to BCNF", "Stanford DB Class", "Study Guide", "Intermediate", 38, "https://www.geeksforgeeks.org/normal-forms-in-dbms/", "functional dependencies closure candidate key 1NF 2NF 3NF BCNF lossless", "Systematic checklist for computing attribute closures, minimal covers, and BCNF decompositions."),
    ("CS303", "Functional Dependencies & Normalization", "Lossless Join & Dependency Preservation Drill", "Gate Vidyalay", "Practice Set", "Advanced", 32, "https://www.gatevidyalay.com/normalization-in-dbms/", "BCNF 3NF lossless decomposition dependency preservation candidate keys", "Exam-focused problems testing subtle differences between 3NF and BCNF."),
    ("CS303", "Transactions & Concurrency Control", "Serializability, Precedence Graphs & 2PL", "CMU 15-445", "Video Lecture", "Advanced", 50, "https://15445.courses.cs.cmu.edu/", "transactions ACID conflict serializability precedence graph 2PL deadlock", "Explains dirty reads, phantom reads, strict 2PL, and cycle testing in precedence graphs."),
    ("CS303", "Transactions & Concurrency Control", "Concurrency Control Practice Workbook", "GeeksforGeeks", "Practice Set", "Intermediate", 35, "https://www.geeksforgeeks.org/concurrency-control-in-dbms/", "schedule serializability view conflict 2PL timestamp ordering recoverability", "Annotated transaction schedules to practice identifying cascadeless and strict histories."),
    ("CS303", "Indexing & B+ Trees", "Interactive B+ Tree Insertion & Search Visualizer", "USFCA CS", "Interactive Lab", "Advanced", 30, "https://www.cs.usfca.edu/~galles/visualization/BPlusTree.html", "B+ tree indexing block factor order fan-out splits leaf pointers", "Watch internal nodes split and leaf links update while estimating disk block I/O depth."),

    ("CS304", "OSI & TCP/IP Reference Models", "Packet Encapsulation Across the 7 OSI Layers", "Cloudflare Learning", "Study Guide", "Foundational", 22, "https://www.cloudflare.com/learning/ddos/glossary/open-systems-interconnection-model-osi/", "OSI TCP/IP encapsulation frames packets segments headers protocols", "Concise breakdown of what each layer adds to a packet from browser click to Ethernet frame."),
    ("CS304", "IPv4 Addressing & Subnetting", "CIDR Subnetting Mastery & Quick Tables", "Practical Networking", "Video Lecture", "Intermediate", 32, "https://www.practicalnetworking.net/stand-alone/subnetting-mastery/", "IPv4 subnetting CIDR VLSM subnet mask network broadcast host range", "Mental-math subnetting method that cuts calculation errors and boosts exam speed."),
    ("CS304", "IPv4 Addressing & Subnetting", "Interactive IPv4 Subnet Calculator Drill", "SubnettingPractice", "Interactive Lab", "Intermediate", 30, "https://subnettingpractice.com/", "subnetting CIDR slash notation hosts VLSM practice quiz", "Unlimited drill questions computing network IDs, usable host ranges, and broadcast addresses."),
    ("CS304", "Routing Protocols (RIP/OSPF/BGP)", "Distance Vector vs Link State Routing", "Kurose & Ross Companion", "Study Guide", "Intermediate", 35, "https://gaia.cs.umass.edu/kurose_ross/index.php", "routing RIP OSPF BGP distance vector link state count-to-infinity", "Side-by-side comparison of Bellman-Ford updates, Dijkstra flooding, and BGP policy routing."),
    ("CS304", "TCP Flow & Congestion Control", "TCP Slow Start, AIMD & Sliding Window Visualized", "Stanford CS144", "Video Lecture", "Advanced", 46, "https://www.geeksforgeeks.org/tcp-congestion-control/", "TCP cwnd slow start congestion avoidance fast retransmit AIMD handshake", "Plots cwnd vs RTT graphs across timeouts and triple duplicate ACKs for crystal-clear intuition."),
    ("CS304", "TCP Flow & Congestion Control", "TCP Congestion Window Numerical Exercises", "Gate Vidyalay", "Practice Set", "Advanced", 30, "https://www.gatevidyalay.com/tcp-congestion-control/", "TCP congestion window ssthresh RTT throughput flow control", "Solved RTT-by-RTT numerical problems tracking slow start thresholds and window resets."),
    ("CS304", "DNS, HTTP & Application Layer", "How DNS Resolution & HTTP/2 Actually Work", "MDN Web Docs", "Study Guide", "Foundational", 25, "https://developer.mozilla.org/en-US/docs/Web/HTTP/Overview", "DNS recursive iterative HTTP status codes persistent connection TLS", "Connects textbook application-layer protocols directly to modern browser DevTools traces."),

    ("MA301", "Propositional & Predicate Logic", "Truth Tables, Equivalences & Quantifiers", "TrevTutor", "Video Lecture", "Foundational", 30, "https://discrete.openmathbooks.org/dmoi3.html", "propositional logic predicate quantifiers tautology De Morgan equivalence", "Builds fluency translating English statements into first-order logic and proving equivalences."),
    ("MA301", "Set Theory & Relations", "Equivalence Relations, Posets & Hasse Diagrams", "Open Discrete Math", "Textbook Chapter", "Foundational", 35, "https://discrete.openmathbooks.org/dmoi3.html", "set theory reflexive symmetric transitive poset Hasse diagram bijection", "Worked checks for relation properties, equivalence classes, and lattice bounds."),
    ("MA301", "Combinatorics & Pigeonhole Principle", "Counting Techniques & Inclusion-Exclusion", "MIT 6.042J", "Video Lecture", "Intermediate", 45, "https://ocw.mit.edu/courses/6-042j-mathematics-for-computer-science-fall-2010/", "combinatorics permutations combinations pigeonhole inclusion-exclusion binomial", "Intuitive counting arguments that prevent double-counting on discrete math exams."),
    ("MA301", "Graph Theory & Connectivity", "Eulerian Paths, Planarity & Graph Coloring", "NPTEL (IIT Madras)", "Video Lecture", "Intermediate", 42, "https://nptel.ac.in/courses/106106183", "graph theory Euler Hamilton planar coloring chromatic number isomorphism", "Covers Euler's formula (V - E + F = 2), bipartite checks, and chromatic polynomials."),
    ("MA301", "Recurrence Relations & Generating Functions", "Solving Linear Recurrences & Master Theorem", "MIT 6.042J", "Study Guide", "Advanced", 40, "https://ocw.mit.edu/courses/6-042j-mathematics-for-computer-science-fall-2010/", "recurrence relations characteristic roots generating functions Master theorem", "Clear worked solutions linking algorithm divide-and-conquer costs to closed-form expressions."),

    ("EC301", "Boolean Algebra & Logic Gates", "Boolean Laws & Universal NAND/NOR Gates", "Neso Academy", "Video Lecture", "Foundational", 28, "https://www.electronics-tutorials.ws/boolean/bool_7.html", "boolean algebra De Morgan NAND NOR minterm maxterm SOP POS", "Fast-paced visual derivation of simplification laws and two-level gate realizations."),
    ("EC301", "Karnaugh Maps & Minimization", "Interactive K-Map Simplifier (2 to 4 Variables)", "32x8 K-Map Lab", "Interactive Lab", "Intermediate", 25, "https://www.electronics-tutorials.ws/boolean/bool_8.html", "Karnaugh map K-map prime implicants don't care SOP POS minimization", "Practice circling adjacent powers of two including wrap-around edges and don't-care cells."),
    ("EC301", "Combinational Circuits (MUX/Adders)", "MUX, Decoders & Full Adder Design Guide", "All About Circuits", "Study Guide", "Intermediate", 34, "https://www.allaboutcircuits.com/textbook/digital/", "combinational circuits multiplexer decoder half adder full adder ripple carry", "Step-by-step circuit truth tables showing how to implement any Boolean function with a MUX."),
    ("EC301", "Sequential Circuits & Flip-Flops", "JK, D & T Flip-Flops + State Table Design", "Neso Academy", "Video Lecture", "Advanced", 44, "https://www.allaboutcircuits.com/textbook/digital/", "sequential circuits flip-flops SR JK D T excitation table FSM counters", "Design synchronous mod-N counters from state diagrams using excitation tables and K-maps."),
]

# Students: (roll_no, name, email, dept, semester, attendance_pct, target_score, profile_dict)
# profile_dict maps subject_code -> (base_score, trend_per_quiz)
STUDENTS_SPEC = [
    (
        "23CSE001", "Aarav Sharma", "aarav.sharma@engcollege.edu", "CSE", 5, 92.0, 88.0,
        {"CS301": (86, 1.8), "CS302": (81, 1.4), "CS303": (90, 1.0), "CS304": (84, 1.2), "MA301": (79, 1.5), "EC301": (82, 0.8)},
    ),
    (
        "23CSE014", "Priya Nair", "priya.nair@engcollege.edu", "CSE", 5, 76.0, 82.0,
        {"CS301": (54, -2.1), "CS302": (61, -1.2), "CS303": (80, 1.1), "CS304": (74, 0.5), "MA301": (58, -1.0), "EC301": (72, 0.8)},
    ),
    (
        "23CSE027", "Rohan Kulkarni", "rohan.k@engcollege.edu", "CSE", 5, 62.0, 75.0,
        {"CS301": (44, -2.4), "CS302": (48, -1.9), "CS303": (56, -0.8), "CS304": (52, -1.5), "MA301": (42, -1.8), "EC301": (59, -0.5)},
    ),
    (
        "23IT008", "Ananya Reddy", "ananya.reddy@engcollege.edu", "IT", 5, 88.0, 85.0,
        {"CS301": (71, 2.8), "CS302": (76, 1.9), "CS303": (85, 1.4), "CS304": (66, 2.4), "MA301": (82, 0.9), "EC301": (77, 1.1)},
    ),
    (
        "23CSE042", "Vikram Desai", "vikram.desai@engcollege.edu", "CSE", 5, 81.0, 80.0,
        {"CS301": (78, 0.6), "CS302": (52, -1.6), "CS303": (79, 0.9), "CS304": (83, 1.1), "MA301": (74, 0.3), "EC301": (68, 0.7)},
    ),
    (
        "23IT019", "Meera Iyer", "meera.iyer@engcollege.edu", "IT", 4, 94.0, 90.0,
        {"CS301": (91, 1.1), "CS302": (87, 1.3), "CS303": (93, 0.8), "CS304": (89, 1.2), "MA301": (88, 1.0), "EC301": (85, 1.5)},
    ),
    (
        "23ECE011", "Siddharth Verma", "siddharth.v@engcollege.edu", "ECE", 4, 67.0, 76.0,
        {"CS301": (49, -1.4), "CS302": (55, -0.9), "CS303": (64, 0.2), "CS304": (58, -1.2), "MA301": (60, 0.4), "EC301": (84, 1.4)},
    ),
    (
        "23CSE055", "Kavya Menon", "kavya.menon@engcollege.edu", "CSE", 5, 85.0, 84.0,
        {"CS301": (67, 2.2), "CS302": (73, 1.6), "CS303": (62, -1.3), "CS304": (79, 0.9), "MA301": (76, 1.2), "EC301": (74, 0.8)},
    ),
    (
        "EDVDEMO", "Arjun Patel", "demo@edvanta.app", "IT", 4, 71.0, 80.0,
        {"CS301": (61, 0.9), "CS302": (63, -0.6), "CS303": (70, 0.7), "CS304": (49, -2.0), "MA301": (55, -0.8), "EC301": (66, 0.5)},
    ),
    (
        "23ECE029", "Neha Joshi", "neha.joshi@engcollege.edu", "ECE", 3, 90.0, 85.0,
        {"CS301": (74, 1.5), "CS302": (72, 1.2), "CS303": (78, 1.1), "CS304": (80, 1.3), "MA301": (69, 2.5), "EC301": (91, 1.0)},
    ),
]


def _clamp(val: float, low: float = 12.0, high: float = 99.0) -> float:
    return max(low, min(high, val))


def seed_database(force: bool = False) -> bool:
    """Initialize schema and populate curriculum, resources, and ML baseline data."""
    init_db()
    seed_demo = os.environ.get("SEED_DEMO_DATA", "true").lower() not in ("0", "false", "no")

    with db_session() as conn:
        existing_subjects = conn.execute("SELECT COUNT(*) FROM subjects").fetchone()[0]
        if existing_subjects > 0 and not force:
            return False

        if force:
            conn.executescript(
                """
                DELETE FROM sessions;
                DELETE FROM study_plan_checks;
                DELETE FROM practice_sessions;
                DELETE FROM resource_progress;
                DELETE FROM quiz_scores;
                DELETE FROM resources;
                DELETE FROM topics;
                DELETE FROM subjects;
                DELETE FROM students;
                """
            )

        # Insert subjects
        subject_ids: Dict[str, int] = {}
        for code, short_name, name, dept, credits, desc in SUBJECTS:
            cur = conn.execute(
                "INSERT INTO subjects (code, short_name, name, department, credits, description) VALUES (?, ?, ?, ?, ?, ?)",
                (code, short_name, name, dept, credits, desc),
            )
            subject_ids[code] = int(cur.lastrowid)

        # Insert topics
        topic_ids: Dict[Tuple[str, str], int] = {}
        topics_by_subject: Dict[str, List[Tuple[int, str, int]]] = {code: [] for code in subject_ids}
        for subj_code, topic_name, diff, prereq, concepts in TOPICS:
            sid = subject_ids[subj_code]
            cur = conn.execute(
                "INSERT INTO topics (subject_id, name, difficulty_level, prerequisites, key_concepts) VALUES (?, ?, ?, ?, ?)",
                (sid, topic_name, diff, prereq, concepts),
            )
            tid = int(cur.lastrowid)
            topic_ids[(subj_code, topic_name)] = tid
            topics_by_subject[subj_code].append((tid, topic_name, diff))

        # Insert resources
        resource_rows = []
        for subj_code, topic_name, title, provider, rtype, diff, dur, url, tags, summary in RESOURCES:
            sid = subject_ids[subj_code]
            tid = topic_ids[(subj_code, topic_name)]
            resource_rows.append((sid, tid, title, provider, rtype, diff, dur, url, tags, summary))
        conn.executemany(
            """
            INSERT INTO resources (subject_id, topic_id, title, provider, resource_type, difficulty, duration_mins, url, tags, summary)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            resource_rows,
        )

        if not seed_demo:
            return True

        # Deterministic random generator so baseline ML metrics & demo account are clean
        rng = random.Random(42)
        base_date = date.today() - timedelta(days=98)
        demo_pw_hash = hash_password("demo1234")
        internal_pw_hash = hash_password("internal-ml-seed-locked")

        quiz_rows = []
        for roll_no, name, email, dept, sem, attendance, target, profile in STUDENTS_SPEC:
            is_demo = 1 if email == "demo@edvanta.app" else 0
            pw_hash = demo_pw_hash if is_demo else internal_pw_hash
            cur = conn.execute(
                """
                INSERT INTO students (
                    roll_no, name, email, password_hash, department, semester,
                    attendance_pct, target_score, timeout_minutes, is_demo
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 2, ?)
                """,
                (roll_no, name, email, pw_hash, dept, sem, attendance, target, is_demo),
            )
            student_id = int(cur.lastrowid)

            # Generate 1 assessment per topic across ~14 weeks + a few extra follow-up quizzes
            for subj_code, (base_sc, trend) in profile.items():
                sid = subject_ids[subj_code]
                subj_topics = topics_by_subject[subj_code]
                for idx, (tid, tname, diff) in enumerate(subj_topics):
                    # Harder topics naturally pull scores down slightly for struggling learners
                    diff_penalty = (diff - 1) * (5.5 if base_sc < 70 else 2.2)
                    raw_pct = base_sc + (idx * trend) - diff_penalty + rng.uniform(-6.5, 6.5)
                    pct = round(_clamp(raw_pct, 18.0, 98.0), 1)
                    max_score = 20.0 if idx % 3 != 2 else 50.0
                    atype = "Quiz" if max_score == 20.0 else ("Midterm" if diff == 3 and idx == len(subj_topics) - 1 else "Lab")
                    score = round((pct / 100.0) * max_score, 1)
                    pct_exact = round((score / max_score) * 100.0, 1)
                    days_offset = int((idx * 18) + rng.randint(0, 14) + (list(subject_ids.keys()).index(subj_code) * 2))
                    taken = min(date.today() - timedelta(days=1), base_date + timedelta(days=days_offset))
                    time_mins = round(rng.uniform(14, 34) + (3.5 if pct < 60 else 0), 1)
                    att_at_quiz = round(_clamp(attendance + rng.uniform(-7.0, 6.0), 42.0, 100.0), 1)
                    title = f"{subj_code} {atype}: {tname.split('&')[0].strip()}"
                    quiz_rows.append(
                        (student_id, sid, tid, title, atype, score, max_score, pct_exact, time_mins, att_at_quiz, taken.isoformat())
                    )

                # Add one recent revision quiz on the hardest topic to create rich trend lines
                if rng.random() < 0.72:
                    tid, tname, diff = subj_topics[-1]
                    raw_pct = base_sc + (len(subj_topics) * trend * 1.15) - ((diff - 1) * (5.0 if base_sc < 68 else 1.8)) + rng.uniform(-5.0, 5.5)
                    pct = round(_clamp(raw_pct, 16.0, 99.0), 1)
                    max_score = 25.0
                    score = round((pct / 100.0) * max_score, 1)
                    pct_exact = round((score / max_score) * 100.0, 1)
                    taken = date.today() - timedelta(days=rng.randint(2, 16))
                    time_mins = round(rng.uniform(16, 30), 1)
                    att_at_quiz = round(_clamp(attendance + rng.uniform(-5.0, 5.0), 42.0, 100.0), 1)
                    quiz_rows.append(
                        (student_id, sid, tid, f"{subj_code} Review Quiz: {tname.split('&')[0].strip()}", "Quiz", score, max_score, pct_exact, time_mins, att_at_quiz, taken.isoformat())
                    )

        conn.executemany(
            """
            INSERT INTO quiz_scores (
                student_id, subject_id, topic_id, assessment_title, assessment_type,
                score, max_score, percentage, time_spent_mins, attendance_at_quiz, taken_date
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            quiz_rows,
        )

        # Add a couple of starter bookmarks/completions so UI feels lived-in
        first_student = conn.execute("SELECT id FROM students WHERE roll_no = '23CSE014'").fetchone()
        if first_student:
            sample_res = conn.execute("SELECT id FROM resources ORDER BY id LIMIT 3").fetchall()
            if len(sample_res) >= 2:
                conn.execute(
                    "INSERT OR IGNORE INTO resource_progress (student_id, resource_id, status) VALUES (?, ?, 'bookmarked')",
                    (first_student[0], sample_res[0][0]),
                )
                conn.execute(
                    "INSERT OR IGNORE INTO resource_progress (student_id, resource_id, status) VALUES (?, ?, 'completed')",
                    (first_student[0], sample_res[1][0]),
                )

    return True
