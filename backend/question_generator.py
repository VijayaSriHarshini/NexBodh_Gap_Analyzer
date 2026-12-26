"""Adaptive & parametric practice question generator for engineering topics.

Combines:
- Dynamic parametric generators (fresh mathematically verified numbers every run)
- Rich conceptual MCQs across Foundational / Intermediate / Advanced tiers
Every question includes a step-by-step hint and detailed explanation.
"""

from __future__ import annotations

import math
import random
from typing import Any, Callable, Dict, List, Optional

Question = Dict[str, Any]


def _make_q(
    prompt: str,
    options: List[str],
    correct_idx: int,
    difficulty: str,
    hint: str,
    explanation: str,
    rng: random.Random,
    topic_name: str = "",
    subject_short: str = "",
) -> Question:
    """Shuffle options deterministically while preserving correct index."""
    correct_text = options[correct_idx]
    unique_opts = []
    for opt in options:
        if opt not in unique_opts:
            unique_opts.append(opt)
    if correct_text not in unique_opts:
        unique_opts[0] = correct_text
    rng.shuffle(unique_opts)
    return {
        "topic_name": topic_name,
        "subject_short": subject_short,
        "difficulty": difficulty,
        "prompt": prompt,
        "options": unique_opts,
        "correct_index": unique_opts.index(correct_text),
        "hint": hint,
        "explanation": explanation,
    }


# ---------------------------------------------------------------------
# Parametric generators (compute exact answers from fresh random inputs)
# ---------------------------------------------------------------------

def _gen_cidr_hosts(rng: random.Random) -> Question:
    prefix = rng.choice([25, 26, 27, 28, 29, 24, 22])
    host_bits = 32 - prefix
    total = 2 ** host_bits
    usable = total - 2
    d1, d2, d3 = 192, 168, rng.randint(1, 200)
    opts = [
        f"{usable} usable hosts",
        f"{total} usable hosts",
        f"{usable + 1} usable hosts",
        f"{max(2, total // 2 - 2)} usable hosts",
    ]
    return _make_q(
        f"How many usable IPv4 host addresses are available in the subnet {d1}.{d2}.{d3}.0/{prefix}?",
        opts,
        0,
        "Intermediate" if prefix >= 24 else "Advanced",
        f"Count host bits as 32 - {prefix}, then subtract the network and broadcast addresses.",
        f"With /{prefix}, there are 32 - {prefix} = {host_bits} host bits. Total addresses = 2^{host_bits} = {total}. Subtracting 2 (network ID and broadcast) leaves {usable} usable hosts.",
        rng,
    )


def _gen_page_faults_fifo(rng: random.Random) -> Question:
    frames = rng.choice([3, 4])
    seq = [rng.randint(0, 5) for _ in range(7)]
    mem: List[int] = []
    faults = 0
    for p in seq:
        if p not in mem:
            faults += 1
            if len(mem) == frames:
                mem.pop(0)
            mem.append(p)
    seq_str = ", ".join(str(x) for x in seq)
    candidates = {faults, max(1, faults - 1), faults + 1, max(1, faults - 2)}
    while len(candidates) < 4:
        candidates.add(min(len(seq), max(candidates) + 1))
    opts = [f"{c} page faults" for c in sorted(candidates)][:4]
    correct_idx = opts.index(f"{faults} page faults")
    return _make_q(
        f"Using FIFO page replacement with {frames} empty frames, how many page faults occur for the reference string: {seq_str}?",
        opts,
        correct_idx,
        "Intermediate",
        "Simulate a queue of size equal to the frame count. Only evict the oldest loaded page on a miss.",
        f"Tracing {seq_str} through a {frames}-frame FIFO queue results in exactly {faults} misses (page faults) and {len(seq) - faults} hits.",
        rng,
    )


def _gen_tlb_emat(rng: random.Random) -> Question:
    hit_pct = rng.choice([80, 85, 90, 95])
    h = hit_pct / 100.0
    tlb = rng.choice([10, 20])
    mem = rng.choice([100, 120, 150])
    emat = h * (tlb + mem) + (1 - h) * (tlb + 2 * mem)
    emat_r = round(emat, 1)
    opts = [
        f"{emat_r} ns",
        f"{round(h * mem + (1 - h) * 2 * mem, 1)} ns",
        f"{round(tlb + mem, 1)} ns",
        f"{round(emat_r + tlb, 1)} ns",
    ]
    return _make_q(
        f"A paged system has a TLB lookup time of {tlb} ns, main memory access time of {mem} ns, and a TLB hit ratio of {hit_pct}%. What is the effective memory access time (EMAT)?",
        opts,
        0,
        "Intermediate",
        "EMAT = h × (TLB + Mem) + (1 - h) × (TLB + 2 × Mem).",
        f"On a hit ({h}), time is {tlb}+{mem}={tlb+mem} ns. On a miss ({round(1-h,2)}), page table + data requires {tlb}+2({mem})={tlb+2*mem} ns. Weighted sum = {emat_r} ns.",
        rng,
    )


def _gen_cpu_fcfs_wait(rng: random.Random) -> Question:
    bursts = [rng.randint(2, 9) for _ in range(3)]
    w0, w1, w2 = 0, bursts[0], bursts[0] + bursts[1]
    avg_w = round((w0 + w1 + w2) / 3.0, 2)
    avg_tat = round((bursts[0] + (w1 + bursts[1]) + (w2 + bursts[2])) / 3.0, 2)
    opts = [
        f"{avg_w} ms",
        f"{avg_tat} ms",
        f"{round((w1 + w2) / 2.0, 2)} ms",
        f"{round(sum(bursts) / 3.0, 2)} ms",
    ]
    return _make_q(
        f"Processes P1, P2, and P3 all arrive at t = 0 with CPU burst times of {bursts[0]}, {bursts[1]}, and {bursts[2]} ms respectively. Under FCFS scheduling, what is the average waiting time?",
        opts,
        0,
        "Foundational",
        "Waiting times are 0, burst(P1), and burst(P1) + burst(P2).",
        f"Waiting times: P1 = 0 ms, P2 = {w1} ms, P3 = {w2} ms. Average waiting time = (0 + {w1} + {w2}) / 3 = {avg_w} ms.",
        rng,
    )


def _gen_bst_max_nodes(rng: random.Random) -> Question:
    h = rng.choice([3, 4, 5, 6])
    max_nodes = (2 ** (h + 1)) - 1
    opts = [
        f"{max_nodes} nodes",
        f"{2 ** h} nodes",
        f"{(2 ** h) - 1} nodes",
        f"{2 ** (h + 1)} nodes",
    ]
    return _make_q(
        f"What is the maximum number of nodes in a binary tree of height {h} (where a single root node has height 0)?",
        opts,
        0,
        "Foundational",
        "Sum 2^0 + 2^1 + ... + 2^h to count all filled levels.",
        f"A full binary tree of height {h} has 2^(h+1) - 1 = 2^{h+1} - 1 = {max_nodes} nodes.",
        rng,
    )


def _gen_tcp_slow_start(rng: random.Random) -> Question:
    init_cwnd = rng.choice([1, 2])
    rtts = rng.choice([3, 4])
    ssthresh = 32
    cwnd = init_cwnd * (2 ** rtts)
    opts = [
        f"{cwnd} MSS",
        f"{init_cwnd + rtts} MSS",
        f"{init_cwnd * (2 ** (rtts - 1))} MSS",
        f"{cwnd + 2} MSS",
    ]
    return _make_q(
        f"In TCP Slow Start (with ssthresh = {ssthresh} MSS and no packet loss), if the initial cwnd is {init_cwnd} MSS, what is cwnd after {rtts} RTTs?",
        opts,
        0,
        "Intermediate",
        "During Slow Start, cwnd doubles every RTT until it reaches ssthresh.",
        f"Slow Start increases cwnd exponentially: {init_cwnd} × 2^{rtts} = {cwnd} MSS (still below/at ssthresh = {ssthresh}).",
        rng,
    )


def _gen_combinatorics_ncr(rng: random.Random) -> Question:
    n = rng.choice([6, 7, 8, 9])
    r = rng.choice([2, 3])
    ans = math.comb(n, r)
    perm = math.perm(n, r)
    opts = [
        str(ans),
        str(perm),
        str(ans + n),
        str(max(1, ans - r)),
    ]
    return _make_q(
        f"How many distinct committees of {r} engineering students can be formed from a pool of {n} students?",
        opts,
        0,
        "Foundational",
        "Order does not matter in a committee — use combinations C(n, r).",
        f"C({n}, {r}) = {n}! / ({r}! × {n-r}!) = {ans}. (Permutations P({n}, {r}) = {perm} would overcount identical teams.)",
        rng,
    )


def _gen_kmap_cells(rng: random.Random) -> Question:
    vars_n = rng.choice([3, 4, 5])
    cells = 2 ** vars_n
    max_group = 2 ** (vars_n - 1)
    opts = [
        f"{cells} cells",
        f"{vars_n * 2} cells",
        f"{max_group} cells",
        f"{cells * 2} cells",
    ]
    return _make_q(
        f"How many cells (minterm slots) are required in a Karnaugh Map for a Boolean function of {vars_n} variables?",
        opts,
        0,
        "Foundational",
        "Each Boolean variable doubles the number of possible truth-table rows.",
        f"An n-variable K-map contains 2^n cells, so for {vars_n} variables it has 2^{vars_n} = {cells} cells.",
        rng,
    )


def _gen_disk_fcfs_seek(rng: random.Random) -> Question:
    start = rng.choice([50, 53, 40])
    reqs = [rng.randint(10, 180) for _ in range(3)]
    dist = abs(start - reqs[0]) + abs(reqs[0] - reqs[1]) + abs(reqs[1] - reqs[2])
    req_str = ", ".join(str(x) for x in reqs)
    opts = [
        f"{dist} cylinders",
        f"{max(reqs) - min(reqs)} cylinders",
        f"{dist + abs(start - reqs[0])} cylinders",
        f"{max(10, dist - 15)} cylinders",
    ]
    return _make_q(
        f"A disk head starts at cylinder {start} and services requests in FCFS order: [{req_str}]. What is the total head movement?",
        opts,
        0,
        "Intermediate",
        "Sum |next - current| for each consecutive request starting at the initial head position.",
        f"|{reqs[0]} - {start}| + |{reqs[1]} - {reqs[0]}| + |{reqs[2]} - {reqs[1]}| = {dist} cylinders.",
        rng,
    )


def _gen_dp_knapsack_complexity(rng: random.Random) -> Question:
    n_sym = rng.choice(["N", "n"])
    w_sym = rng.choice(["W", "C"])
    opts = [
        f"O({n_sym} · {w_sym})",
        f"O(2^{n_sym})",
        f"O({n_sym} log {w_sym})",
        f"O({n_sym}²)",
    ]
    return _make_q(
        f"What is the standard bottom-up dynamic programming time complexity for the 0/1 Knapsack problem with {n_sym} items and capacity {w_sym}?",
        opts,
        0,
        "Intermediate",
        "The DP table has one dimension for item index and one for remaining capacity.",
        f"We fill a table of size ({n_sym}+1) × ({w_sym}+1) in O(1) per state, yielding pseudo-polynomial time O({n_sym} · {w_sym}).",
        rng,
    )


PARAMETRIC_BY_TOPIC: Dict[str, List[Callable[[random.Random], Question]]] = {
    "IPv4 Addressing & Subnetting": [_gen_cidr_hosts],
    "Virtual Memory & Page Replacement": [_gen_page_faults_fifo],
    "Memory Management & Paging": [_gen_tlb_emat],
    "CPU Scheduling Algorithms": [_gen_cpu_fcfs_wait],
    "Trees & BST Traversals": [_gen_bst_max_nodes],
    "TCP Flow & Congestion Control": [_gen_tcp_slow_start],
    "Combinatorics & Pigeonhole Principle": [_gen_combinatorics_ncr],
    "Karnaugh Maps & Minimization": [_gen_kmap_cells],
    "File Systems & Disk Scheduling": [_gen_disk_fcfs_seek],
    "Dynamic Programming": [_gen_dp_knapsack_complexity],
}


# ---------------------------------------------------------------------
# Curated conceptual MCQ bank covering all 29 topics
# (difficulty, prompt, options[4], correct_idx, hint, explanation)
# ---------------------------------------------------------------------
STATIC_BANK: Dict[str, List[tuple]] = {
    "Arrays & Hashing": [
        ("Foundational", "What is the average-case lookup time complexity of a well-sized hash table using chaining?", ["O(1)", "O(log n)", "O(n)", "O(n log n)"], 0, "Hash functions map keys directly to a bucket index.", "With a low load factor and uniform hash function, bucket chains stay constant length, giving O(1) average lookup."),
        ("Intermediate", "Which technique finds a contiguous subarray with a target sum in O(n) time when negative numbers are allowed?", ["Prefix sum + hash map", "Sliding window (two pointers)", "Binary search on subarray length", "Greedy sorting"], 0, "Sliding windows break when negatives can shrink or grow sums unpredictably.", "Storing seen prefix sums in a hash map checks if (current_sum - target) appeared earlier in O(1) per element."),
        ("Advanced", "When does hash table performance degrade to O(n) per operation?", ["When all keys hash to the same bucket", "When the table uses prime-sized capacity", "When keys are strings instead of integers", "When values are sorted before insertion"], 0, "Think about the worst-case chain length.", "High collision rates cluster all n keys into a single bucket/probe sequence, turning lookup into linear search."),
    ],
    "Recursion & Backtracking": [
        ("Foundational", "What happens when a recursive function omits a reachable base case?", ["Stack overflow error", "Automatic conversion to a loop", "Returns 0 by default", "O(1) tail execution"], 0, "Each recursive call consumes space on the call stack.", "Unbounded recursive calls keep pushing activation frames until the call stack runs out of memory."),
        ("Intermediate", "How does backtracking differ from brute-force recursion?", ["It prunes invalid partial states early", "It never uses a call stack", "It always runs in O(n²)", "It sorts inputs before every call"], 0, "Think of N-Queens skipping unsafe columns before recursing deeper.", "Backtracking abandons branches as soon as a constraint is violated, dramatically reducing explored search states."),
        ("Advanced", "Generating all subsets of a set of n distinct elements requires what minimum time complexity?", ["O(n · 2^n)", "O(n²)", "O(n!)", "O(2^n / n)"], 0, "Count how many subsets exist and their average size.", "There are 2^n subsets, and copying each subset takes O(n) time on average, yielding O(n · 2^n)."),
    ],
    "Trees & BST Traversals": [
        ("Foundational", "Which traversal prints keys of a Binary Search Tree (BST) in strictly sorted ascending order?", ["Inorder (Left-Root-Right)", "Preorder (Root-Left-Right)", "Postorder (Left-Right-Root)", "Level-order (BFS)"], 0, "Remember the BST invariant: left < root < right.", "Inorder visits the entire smaller left subtree, then root, then larger right subtree, producing sorted order."),
        ("Intermediate", "Which sequence of rotations fixes a Left-Right (LR) imbalance in an AVL tree?", ["Left rotation on child, then right rotation on root", "Single right rotation on root", "Single left rotation on root", "Right rotation on child, then left rotation on root"], 0, "First straighten the zig-zag into a Left-Left line.", "Rotating the left child left turns the LR zig-zag into LL, which a single right rotation at the root balances."),
        ("Advanced", "What is the worst-case height of a BST formed by inserting n already-sorted integers without balancing?", ["n - 1 (skewed chain)", "log2(n)", "sqrt(n)", "n / 2"], 0, "Each new value goes exclusively to the right child.", "Sorted insertion produces a degenerate linked list of height n - 1, degrading search to O(n)."),
    ],
    "Graph Algorithms & Shortest Paths": [
        ("Foundational", "Which graph traversal guarantees the shortest path in terms of number of edges on an unweighted graph?", ["Breadth-First Search (BFS)", "Depth-First Search (DFS)", "Kruskal's algorithm", "Topological sort"], 0, "Which traversal explores vertices strictly layer by layer?", "BFS discovers nodes in increasing order of edge distance from the source, ensuring the first visit is shortest."),
        ("Intermediate", "Why can Dijkstra's algorithm fail on graphs with negative edge weights?", ["A finalized vertex may later be reachable via a shorter negative path", "Min-heaps cannot store negative numbers", "It enters an infinite loop on positive cycles", "It ignores edge weights completely"], 0, "Dijkstra assumes path weights never decrease once popped.", "Its greedy invariant breaks when a negative edge reduces the distance to an already-settled vertex."),
        ("Advanced", "Which algorithm detects negative-weight cycles reachable from a source vertex in O(V · E) time?", ["Bellman-Ford", "Prim's MST", "Floyd-Warshall in O(V + E)", "Tarjan's SCC"], 0, "Relax all edges V - 1 times and check one more pass.", "If any edge can still be relaxed on the V-th iteration, a reachable negative-weight cycle exists."),
    ],
    "Dynamic Programming": [
        ("Foundational", "Which two properties must a problem have to be solved effectively with Dynamic Programming?", ["Optimal substructure & overlapping subproblems", "Greedy choice & sorted input", "Acyclic graph & negative weights", "Constant memory & recursion"], 0, "Think about why plain recursion wastes time on Fibonacci(n).", "Optimal substructure lets us build big answers from small ones; overlapping subproblems let us cache repeated states."),
        ("Intermediate", "How does memoization differ from tabulation in Dynamic Programming?", ["Memoization is top-down recursion with caching; tabulation is bottom-up iteration", "Memoization uses O(1) space always", "Tabulation cannot solve 2D problems", "Memoization only works on trees"], 0, "Compare starting from f(n) vs starting from f(0), f(1).", "Memoization computes states lazily via recursion and a cache; tabulation iteratively fills the DP table from base cases."),
        ("Advanced", "What is the DP recurrence for Longest Common Subsequence (LCS) when characters A[i] and B[j] match?", ["dp[i][j] = 1 + dp[i-1][j-1]", "dp[i][j] = max(dp[i-1][j], dp[i][j-1])", "dp[i][j] = dp[i-1][j-1]", "dp[i][j] = 1 + min(dp[i-1][j], dp[i][j-1])"], 0, "When characters match, extend the subsequence diagonally.", "Matching characters contribute +1 to the LCS of the shorter prefixes A[0..i-1] and B[0..j-1]."),
    ],
    "CPU Scheduling Algorithms": [
        ("Foundational", "Which scheduling algorithm suffers most from the 'convoy effect' when a long CPU burst arrives first?", ["First-Come, First-Served (FCFS)", "Round Robin (small quantum)", "Shortest Remaining Time First", "Multilevel Feedback Queue"], 0, "Short jobs stuck behind one huge batch job wait a long time.", "In non-preemptive FCFS, every short job waits for the long leading process to finish completely."),
        ("Intermediate", "As the time quantum in Round Robin becomes very large (approaching infinity), Round Robin behaves like:", ["FCFS", "SJF", "Priority Scheduling", "LIFO"], 0, "No process gets preempted before completing its burst.", "Without preemption occurring within a burst, processes finish strictly in arrival order like FCFS."),
        ("Advanced", "Which metric measures the time from process submission to the very first CPU response (critical for interactive apps)?", ["Response time", "Turnaround time", "Throughput", "CPU utilization"], 0, "Interactive terminals care about how fast the first output appears.", "Response time tracks initial latency from arrival to first scheduled execution, unlike total completion time."),
    ],
    "Process Synchronization & Deadlocks": [
        ("Foundational", "Which of the following is NOT one of the four Coffman conditions necessary for deadlock?", ["Preemption", "Mutual exclusion", "Hold and wait", "Circular wait"], 0, "If the OS can forcibly take back resources, deadlock breaks.", "Deadlock requires NO preemption alongside mutual exclusion, hold and wait, and circular wait."),
        ("Intermediate", "What does Banker's algorithm check before granting a resource request?", ["Whether the resulting state remains a 'safe state'", "Whether CPU utilization exceeds 90%", "Whether all processes have equal priority", "Whether semaphores are binary"], 0, "A safe state guarantees some order lets every process finish.", "It simulates allocation and verifies a safe execution sequence exists so deadlock cannot occur."),
        ("Advanced", "A counting semaphore is initialized to 4. After 6 wait() operations and 3 signal() operations, its value is:", ["1", "-1", "2", "0"], 0, "Start at 4, subtract 6 for wait(), add 3 for signal().", "4 - 6 + 3 = 1 (assuming standard textbook signed-semaphore bookkeeping or net available permits)."),
    ],
    "Memory Management & Paging": [
        ("Foundational", "Paging eliminates external fragmentation but can still introduce which type of fragmentation?", ["Internal fragmentation", "Dynamic relocation", "Disk thrashing on every word", "Stack overflow"], 0, "The last page of a process may not be completely filled.", "If a process needs 4.2 pages, 0.8 of the final frame goes unused — classic internal fragmentation."),
        ("Intermediate", "What is the purpose of a Translation Lookaside Buffer (TLB)?", ["Cache recent virtual-to-physical page translations", "Store swapped-out disk blocks", "Prevent buffer overflows", "Schedule ready processes"], 0, "Accessing the page table in RAM on every memory reference doubles latency.", "The TLB is a fast associative hardware cache keeping hot page table entries close to the CPU."),
        ("Advanced", "Why do 64-bit operating systems use multi-level (hierarchical) page tables instead of a single flat table?", ["Flat tables would consume massive contiguous RAM per process", "Multi-level tables require zero TLB lookups", "Flat tables cannot map code segments", "Hierarchical tables disable paging"], 0, "Most processes use only tiny sparse regions of a 64-bit address space.", "Multi-level tables allocate inner page tables only for actively used virtual regions, saving huge memory."),
    ],
    "Virtual Memory & Page Replacement": [
        ("Foundational", "Which page replacement algorithm serves as the theoretical lower bound on page faults (not implementable online)?", ["Optimal (Belady's MIN)", "FIFO", "Clock (Second-Chance)", "LRU"], 0, "It requires knowing future memory references.", "Optimal replaces the page that will not be used for the longest time in the future."),
        ("Intermediate", "Belady's anomaly — where adding more frames paradoxically increases page faults — can occur in:", ["FIFO", "LRU", "Optimal", "All stack algorithms"], 0, "Only non-stack algorithms violate the inclusion property.", "FIFO is not a stack algorithm, so certain reference strings incur more faults when given extra frames."),
        ("Advanced", "When a system experiences 'thrashing', what is the typical symptom?", ["High paging activity and very low CPU utilization", "Zero disk I/O with 100% CPU", "Constant cache hits inside L1", "Zero context switches"], 0, "Processes spend nearly all time swapping pages in and out.", "Insufficient resident frames cause perpetual page faults, starving the CPU of productive work."),
    ],
    "File Systems & Disk Scheduling": [
        ("Foundational", "Which disk scheduling algorithm serves the pending request closest to the current head position first?", ["SSTF (Shortest Seek Time First)", "FCFS", "SCAN", "C-LOOK"], 0, "Greedy choice minimizes immediate cylinder jump.", "SSTF chooses the nearest cylinder next, reducing average seek time though distant requests may starve."),
        ("Intermediate", "Why is C-SCAN often preferred over standard SCAN for uniform response times?", ["It serves requests in only one sweep direction, treating cylinders circularly", "It never touches outer tracks", "It eliminates rotational latency completely", "It uses zero queue memory"], 0, "In regular SCAN, freshly arrived requests near the edge just passed wait longest.", "C-SCAN jumps back to the start without servicing during the return sweep, providing fairer wait variance."),
        ("Advanced", "In a Unix inode, why are single-, double-, and triple-indirect block pointers used?", ["To support both tiny files quickly and very large files scalably", "To encrypt file names", "To store multiple copies for RAID", "To replace directory entries"], 0, "Direct pointers cover small files with minimal indirection.", "Direct pointers keep small-file reads fast, while nested indirect blocks expand maximum file size exponentially."),
    ],
    "ER Modeling & Relational Algebra": [
        ("Foundational", "In an ER diagram, what defines a 'weak entity'?", ["It lacks a primary key of its own and depends on an owner entity", "It has more than 5 attributes", "It participates in zero relationships", "It stores only numeric fields"], 0, "Think of a Dependent record tied to an Employee.", "A weak entity uses a partial key combined with its identifying owner's primary key via double-outlined notation."),
        ("Intermediate", "Which relational algebra operator is used to answer 'find students who enrolled in ALL core courses'?", ["Division (÷)", "Projection (π)", "Natural Join (⋈)", "Cartesian Product (×)"], 0, "Universal quantification ('for all') maps to one classic operator.", "Relational division returns tuples in relation R that are associated with every tuple in divisor S."),
        ("Advanced", "To avoid an extra table when converting a 1:N relationship to relations, where do you place the foreign key?", ["On the 'N' (many) side table referencing the '1' side", "On the '1' side referencing the 'N' side", "In a brand new table with both keys only", "Inside neither table"], 0, "Each child row points to exactly one parent row.", "Putting the parent's primary key on the 'many' side keeps every attribute atomic without repeating groups."),
    ],
    "SQL Queries & Joins": [
        ("Foundational", "Which SQL clause filters grouped aggregate results AFTER GROUP BY executes?", ["HAVING", "WHERE", "DISTINCT", "ORDER BY"], 0, "WHERE filters individual rows before grouping.", "HAVING evaluates conditions like COUNT(*) > 3 after rows have been collapsed into groups."),
        ("Intermediate", "What does a LEFT OUTER JOIN return when a row in the left table has no matching row in the right table?", ["The left row with NULLs for right-table columns", "The row is discarded", "A syntax error occurs", "Duplicate copies of the previous row"], 0, "All rows from the left side are always preserved.", "Unmatched left rows remain in the output padded with NULL values for the right relation's attributes."),
        ("Advanced", "Which SQL window function assigns consecutive ranks (1, 2, 2, 3) with NO gaps on ties?", ["DENSE_RANK()", "RANK()", "ROW_NUMBER()", "NTILE()"], 0, "Standard RANK() skips to 4 after two tied 2s.", "DENSE_RANK() keeps rankings compact without skipping integers when ties occur."),
    ],
    "Functional Dependencies & Normalization": [
        ("Foundational", "Which normal form eliminates partial dependencies of non-prime attributes on a composite candidate key?", ["2NF", "1NF", "BCNF", "UNF"], 0, "This only matters when a candidate key has two or more attributes.", "Second Normal Form ensures every non-prime attribute depends on the whole candidate key, not just part of it."),
        ("Intermediate", "A relation is in BCNF if for every non-trivial functional dependency X → Y:", ["X is a superkey", "Y is a prime attribute", "X contains no foreign keys", "There are at most two columns"], 0, "BCNF is stricter than 3NF because it removes the 'Y is prime' exception.", "BCNF requires every determinant X in a non-trivial FD to be a superkey of the relation."),
        ("Advanced", "When decomposing a relation into 3NF vs BCNF, which guarantee can ALWAYS be achieved simultaneously in 3NF?", ["Lossless join AND dependency preservation", "Zero NULL values ever", "Fewer tables than BCNF always", "Guaranteed single-column keys"], 0, "BCNF occasionally sacrifices dependency preservation.", "Synthesis into 3NF always guarantees both lossless-join decomposition and preservation of all functional dependencies."),
    ],
    "Transactions & Concurrency Control": [
        ("Foundational", "In ACID transactions, what does 'Isolation' guarantee?", ["Concurrent transactions execute without exposing partial uncommitted effects", "Data survives power outages on disk", "Every query runs in under 1 ms", "Foreign keys are auto-indexed"], 0, "Think of a user seeing a balance halfway through a transfer.", "Isolation ensures concurrent executions behave as if transactions were serialized without interference."),
        ("Intermediate", "How do you test whether a schedule is conflict serializable?", ["Build its precedence graph and check that it is acyclic", "Count the number of COMMIT statements", "Verify every transaction has one read and one write", "Sort operations alphabetically"], 0, "Draw directed edges Ti → Tj for conflicting operations.", "A schedule is conflict serializable if and only if its precedence (serialization) graph contains no cycles."),
        ("Advanced", "Strict Two-Phase Locking (Strict 2PL) prevents cascading rollbacks by:", ["Holding all exclusive write locks until commit or abort", "Releasing locks immediately after every write", "Disabling read locks completely", "Running only one transaction per hour"], 0, "Preventing other transactions from reading uncommitted writes stops dirty reads.", "Holding exclusive locks until transaction end guarantees strict, recoverable, and cascadeless schedules."),
    ],
    "Indexing & B+ Trees": [
        ("Foundational", "In a B+ Tree index, where are all actual data records (or record pointers) stored?", ["Only in the leaf nodes", "Evenly split between root and leaves", "Only in the root node", "Outside the tree in a stack"], 0, "Internal nodes act purely as routing guides.", "Because internal nodes omit data pointers, they fit more keys (higher fan-out), keeping tree height tiny."),
        ("Intermediate", "Why do linked leaf nodes make B+ Trees vastly superior to plain B-Trees for SQL range queries (BETWEEN)?", ["Range scans follow leaf pointers sequentially without re-traversing upward", "Leaf nodes are stored in CPU registers", "B-Trees cannot store integers", "B+ Trees require no splits"], 0, "Find the starting key once, then walk sideways.", "Linked leaves turn range scans into fast sequential leaf traversal instead of repeated tree descents."),
        ("Advanced", "What happens when a dense index is built on a sorted table vs a sparse index?", ["Dense has one entry per record; sparse has one entry per data block", "Sparse requires more disk space", "Dense works only on unsorted files", "Sparse works only for hash indexes"], 0, "Compare indexing every row vs indexing only block anchors.", "Sparse indexes save space dramatically because they only store the first key of each ordered disk block."),
    ],
    "OSI & TCP/IP Reference Models": [
        ("Foundational", "Which OSI layer is responsible for end-to-end reliable byte-stream delivery and port-based multiplexing?", ["Transport Layer (Layer 4)", "Network Layer (Layer 3)", "Data Link Layer (Layer 2)", "Session Layer (Layer 5)"], 0, "Think TCP and UDP.", "Layer 4 (Transport) uses ports, segmentation, flow control, and reliability (in TCP) between processes."),
        ("Intermediate", "What is the protocol data unit (PDU) at the Data Link Layer (Layer 2)?", ["Frame", "Packet", "Segment", "Stream"], 0, "Application=Data, Transport=Segment, Network=Packet, Link=?", "Layer 2 encapsulates network packets inside frames with MAC addresses and FCS checksums."),
        ("Advanced", "In the TCP/IP 4-layer model, which OSI layers are combined into the single Application Layer?", ["Application, Presentation, and Session", "Network, Data Link, and Physical", "Transport and Network", "Session and Transport"], 0, "Layers 5, 6, and 7 collapse together.", "TCP/IP delegates encryption, encoding, and session state to application protocols inside the top layer."),
    ],
    "IPv4 Addressing & Subnetting": [
        ("Foundational", "What is the dotted-decimal subnet mask equivalent to CIDR prefix /26?", ["255.255.255.192", "255.255.255.128", "255.255.255.224", "255.255.255.240"], 0, "26 ones leaves 2 ones (128 + 64) in the fourth octet.", "Binary 11000000 in the last octet equals 128 + 64 = 192, so /26 is 255.255.255.192."),
        ("Intermediate", "Which technique allocates subnet masks of different sizes to subnets according to actual host demand?", ["VLSM (Variable Length Subnet Masking)", "ARP Spoofing", "NAT Traversal", "Broadcast Storming"], 0, "Avoid wasting /24 blocks on tiny 2-host point-to-point links.", "VLSM assigns tightly fitted prefixes (e.g., /30 for links, /26 for offices) to conserve IPv4 address space."),
        ("Advanced", "Which address in 192.168.10.0/26 is the directed broadcast address?", ["192.168.10.63", "192.168.10.64", "192.168.10.62", "192.168.10.255"], 0, "Block size is 64; broadcast is the last address before the next subnet.", "The subnet spans 192.168.10.0–192.168.10.63, making .63 the broadcast address."),
    ],
    "Routing Protocols (RIP/OSPF/BGP)": [
        ("Foundational", "Which routing protocol uses hop count as its sole metric with a maximum valid distance of 15 hops?", ["RIP", "OSPF", "BGP", "IS-IS"], 0, "Classic distance-vector protocol where 16 means unreachable.", "RIP (Routing Information Protocol) swaps distance vectors with neighbors and treats hop count 16 as infinity."),
        ("Intermediate", "OSPF computes shortest paths using which underlying graph algorithm?", ["Dijkstra's algorithm (Link State)", "Bellman-Ford (Distance Vector)", "Kruskal's MST", "Flood-only spanning tree"], 0, "Every OSPF router holds the complete area topology map.", "Using flooded Link-State Advertisements, each router builds the LSDB and runs Dijkstra locally."),
        ("Advanced", "Why is Split Horizon combined with Poison Reverse used in distance-vector routing?", ["To prevent routing loops and mitigate count-to-infinity", "To encrypt BGP announcements", "To increase hop count limits", "To replace IPv4 masks"], 0, "Don't advertise a route back to the neighbor you learned it from.", "Blocking or poisoning reverse advertisements stops neighboring routers from bouncing stale routes infinitely."),
    ],
    "TCP Flow & Congestion Control": [
        ("Foundational", "What three messages establish a TCP connection in the standard three-way handshake?", ["SYN → SYN-ACK → ACK", "FIN → ACK → SYN", "GET → OK → ACK", "PING → PONG → ACK"], 0, "Client synchronizes, server acknowledges & synchronizes, client acknowledges.", "Both endpoints exchange initial sequence numbers cleanly via SYN, SYN-ACK, and ACK."),
        ("Intermediate", "When TCP detects congestion via a timeout event (no ACKs received), how does it adjust ssthresh and cwnd?", ["ssthresh = cwnd/2, cwnd drops to 1 MSS", "cwnd increases linearly by 1 MSS", "ssthresh doubles immediately", "cwnd drops to half without slow start"], 0, "A full timeout signals severe congestion compared to duplicate ACKs.", "Classic TCP Tahoe/Reno cuts ssthresh in half and resets cwnd to 1 MSS to restart conservatively."),
        ("Advanced", "During TCP Congestion Avoidance (AIMD), cwnd grows approximately by how much each RTT without loss?", ["+1 MSS (linear growth)", "×2 (exponential growth)", "+10 MSS", "Remains fixed forever"], 0, "Additive Increase, Multiplicative Decrease.", "In Congestion Avoidance, TCP gently probes bandwidth with +1 MSS per RTT instead of doubling."),
    ],
    "DNS, HTTP & Application Layer": [
        ("Foundational", "Which HTTP status code indicates a resource was successfully created on the server (commonly returned by POST)?", ["201 Created", "200 OK", "304 Not Modified", "403 Forbidden"], 0, "Look in the 2xx success family.", "201 Created specifically signals that a new server resource resulted from the request."),
        ("Intermediate", "What is the key advantage of persistent HTTP connections (keep-alive)?", ["Multiple requests/responses reuse a single TCP connection", "DNS lookups are permanently skipped", "Encryption is no longer needed", "Headers are removed completely"], 0, "Avoid repeating the TCP handshake and slow start for every asset.", "Keep-alive cuts round-trip latency drastically by reusing the established socket across page assets."),
        ("Advanced", "How does an iterative DNS query differ from a recursive DNS query?", ["The server returns a referral to the next best nameserver instead of fetching the final answer", "It uses TCP port 443 exclusively", "It never caches answers", "It resolves IP addresses back to domains only"], 0, "Think of a librarian handing you the floor number vs fetching the book.", "In iterative resolution, the querying resolver follows referrals step by step (Root → TLD → Authoritative)."),
    ],
    "Propositional & Predicate Logic": [
        ("Foundational", "Which statement is logically equivalent to the implication P → Q?", ["¬P ∨ Q", "P ∧ ¬Q", "¬Q → P", "P ∨ Q"], 0, "Check the single row where P → Q is false (P=T, Q=F).", "P → Q is false only when P is true and Q is false — identical to ¬P ∨ Q."),
        ("Intermediate", "By De Morgan's law for quantifiers, ¬(∀x P(x)) is equivalent to:", ["∃x ¬P(x)", "∀x ¬P(x)", "¬∃x P(x)", "∃x P(x)"], 0, "'Not everyone passed' means 'someone did not pass.'", "Negating a universal quantifier flips it to an existential quantifier over the negated predicate."),
        ("Advanced", "A compound proposition that evaluates to True under EVERY possible truth assignment is called a:", ["Tautology", "Contradiction", "Contingency", "Converse"], 0, "Example: P ∨ ¬P.", "A tautology is universally valid regardless of component truth values."),
    ],
    "Set Theory & Relations": [
        ("Foundational", "An equivalence relation must satisfy which three properties?", ["Reflexive, symmetric, and transitive", "Reflexive, antisymmetric, and transitive", "Irreflexive, symmetric, and injective", "Bijective, surjective, and associative"], 0, "Think of the '=' equality relation.", "Equivalence partitions a set into disjoint classes using reflexivity, symmetry, and transitivity."),
        ("Intermediate", "A function that is both injective (one-to-one) and surjective (onto) is called:", ["Bijective", "Inverse-free", "Symmetric", "Idempotent"], 0, "Only these functions have a true inverse.", "A bijection pairs every element of the domain with a unique element of the codomain covering all elements."),
        ("Advanced", "Which diagram visually represents a finite partially ordered set (poset) by omitting reflexive loops and transitive edges?", ["Hasse diagram", "Precedence graph", "Karnaugh map", "Euler diagram"], 0, "It draws cover relations upward.", "A Hasse diagram strips redundant edges so order flows strictly upward."),
    ],
    "Combinatorics & Pigeonhole Principle": [
        ("Foundational", "By the Pigeonhole Principle, if 13 students sit in a room, at least two must share the same:", ["Birth month", "Exact birthday", "Last name", "Shoe size"], 0, "There are 12 months in a year.", "Placing 13 items (students) into 12 bins (months) guarantees at least one bin holds ⌈13/12⌉ = 2 items."),
        ("Intermediate", "How many elements are in A ∪ B according to the Principle of Inclusion-Exclusion?", ["|A| + |B| - |A ∩ B|", "|A| + |B| + |A ∩ B|", "|A| × |B|", "|A| - |B|"], 0, "Subtract what got counted twice.", "Adding |A| and |B| double-counts their overlap, so subtract |A ∩ B| once."),
        ("Advanced", "How many binary strings of length n contain NO two consecutive 1s?", ["Fibonacci number F(n+2)", "2^(n-1)", "n!", "n² + 1"], 0, "Try n=1 (2), n=2 (3), n=3 (5), n=4 (8).", "Valid strings follow f(n) = f(n-1) + f(n-2) depending on whether they end in 0 or 10."),
    ],
    "Graph Theory & Connectivity": [
        ("Foundational", "For any simple connected planar graph, Euler's formula relates vertices V, edges E, and faces F as:", ["V - E + F = 2", "V + E + F = 2", "V - E - F = 1", "V + E - F = 0"], 0, "Check on a triangle: V=3, E=3, F=2 (inside + outside).", "3 - 3 + 2 = 2 always holds for connected planar drawings."),
        ("Intermediate", "A connected undirected graph has an Eulerian circuit if and only if:", ["Every vertex has even degree", "Exactly two vertices have odd degree", "It is complete", "It contains no triangles"], 0, "Every time you enter a vertex you must be able to leave it.", "Even degree guarantees every entrance edge can pair with a fresh exit edge back to the start."),
        ("Advanced", "What is the chromatic number of any non-empty bipartite graph (with at least one edge)?", ["2", "3", "V", "1"], 0, "Color one partition red and the other blue.", "No edges exist inside either partition, so two colors suffice to avoid adjacent conflicts."),
    ],
    "Recurrence Relations & Generating Functions": [
        ("Foundational", "By the Master Theorem, T(n) = 2T(n/2) + O(n) solves to:", ["O(n log n)", "O(n)", "O(n²)", "O(log n)"], 0, "This is the classic Merge Sort recurrence.", "Here a=2, b=2, log_b(a)=1 matching f(n)=n^1, yielding Case 2: O(n log n)."),
        ("Intermediate", "For T(n) = 4T(n/2) + O(n), which term dominates in the Master Theorem?", ["Leaf work: O(n²)", "Root work: O(n)", "Balanced: O(n log n)", "Constant: O(1)"], 0, "Compute n^(log_2(4)).", "Since log_2(4) = 2 > 1, Case 1 applies and T(n) = Θ(n²)."),
        ("Advanced", "If the characteristic equation of a linear homogeneous recurrence has a repeated root r of multiplicity 2, the general term includes:", ["(A + B·n) · r^n", "A · r^(2n)", "A · r^n + B · r^(-n)", "A · n!"], 0, "Analogous to repeated roots in differential equations.", "Linear independence requires multiplying the duplicate root term by n."),
    ],
    "Boolean Algebra & Logic Gates": [
        ("Foundational", "Which pair of logic gates are each 'universal' (capable of building any Boolean function alone)?", ["NAND and NOR", "AND and OR", "XOR and XNOR", "AND and NOT only individually"], 0, "You can construct NOT, AND, and OR from just one of these gates.", "By tying inputs together and applying De Morgan's law, NAND alone or NOR alone realizes every Boolean function."),
        ("Intermediate", "By De Morgan's Theorem, the complement of (A · B) equals:", ["A' + B'", "A' · B'", "(A + B)'", "A + B"], 0, "Break the line, change the sign.", "Negating an AND produces an OR of the negated inputs: (A·B)' = A' + B'."),
        ("Advanced", "In Sum of Products (SOP) form, a minterm m_i represents a row where the output function equals:", ["1", "0", "Don't care (X)", "Clock edge"], 0, "SOP ORs together the active true rows.", "Each minterm corresponds to a unique input combination evaluating to output 1."),
    ],
    "Karnaugh Maps & Minimization": [
        ("Foundational", "Valid rectangular groupings of 1s in a Karnaugh Map must always have sizes that are:", ["Powers of 2 (1, 2, 4, 8, ...)", "Odd integers", "Multiples of 3", "Prime numbers"], 0, "Each doubling cancels one Boolean variable.", "Grouping 2^k adjacent cells eliminates k variables cleanly using Gray code adjacency."),
        ("Intermediate", "How should 'don't care' (X) cells be used when minimizing a K-Map?", ["Include them only when they enlarge a group of 1s", "Always force every X to 1", "Always ignore them", "Circle all Xs together in their own group"], 0, "You only care about simplifying the required 1s.", "Treating helpful Xs as 1s enables larger power-of-two groups while avoiding unnecessary extra terms."),
        ("Advanced", "Why are K-Map rows and columns ordered using Gray code (00, 01, 11, 10) instead of binary?", ["Adjacent cells differ by exactly one bit", "It sorts minterms numerically", "It requires fewer wires", "It removes don't cares"], 0, "Look at the transition from 01 to 11.", "Single-bit adjacency guarantees neighboring cells factor cleanly into simplified product terms."),
    ],
    "Combinational Circuits (MUX/Adders)": [
        ("Foundational", "How many select lines are required to control an 8:1 Multiplexer (MUX)?", ["3", "8", "4", "2"], 0, "Solve 2^s = 8.", "An 8-input MUX needs log2(8) = 3 select lines to choose one input line."),
        ("Intermediate", "How does a Full Adder differ from a Half Adder?", ["A Full Adder accepts a Carry-In input bit", "A Full Adder cannot output Carry-Out", "A Full Adder requires a clock signal", "A Full Adder adds 8-bit numbers"], 0, "Chaining bit positions needs carry propagation.", "Full Adders sum A, B, and Cin so they can cascade into multi-bit ripple-carry adders."),
        ("Advanced", "What is the primary limitation of a ripple-carry adder for wide operands (e.g., 64-bit)?", ["Linear carry propagation delay across all stages", "Uses flip-flops instead of gates", "Cannot add zero", "Requires floating-point normalization"], 0, "Bit 63 must wait for carry from bit 62.", "Carry-lookahead adders overcome this linear ripple bottleneck by computing carries in parallel."),
    ],
    "Sequential Circuits & Flip-Flops": [
        ("Foundational", "Which flip-flop eliminates the invalid/forbidden input state (S=1, R=1) of an SR flip-flop by toggling?", ["JK flip-flop", "D latch", "Basic NOR SR latch", "Tri-state buffer"], 0, "When both inputs are 1, Q switches to Q'.", "The JK flip-flop defines J=1, K=1 as a clean toggle operation."),
        ("Intermediate", "How many flip-flops are minimally required to build a synchronous MOD-10 (decade) counter?", ["4", "10", "3", "5"], 0, "Find the smallest n where 2^n ≥ 10.", "3 flip-flops count up to 8 states; 4 flip-flops yield 16 states, enough to represent states 0–9."),
        ("Advanced", "In a Moore Finite State Machine (FSM), outputs depend exclusively on:", ["The present state", "Both present state and current inputs", "Only the clock frequency", "Past inputs ignoring state"], 0, "Compare Moore vs Mealy output placement.", "Moore outputs are tied strictly to states (glitch-free across input changes), whereas Mealy outputs depend on state and input."),
    ],
}


def generate_practice_quiz(
    topic_name: str,
    subject_short: str,
    difficulty: str = "Adaptive",
    mastery_score: Optional[float] = None,
    count: int = 5,
    seed: Optional[int] = None,
) -> Dict[str, Any]:
    """Generate a personalized practice quiz mixing parametric and conceptual MCQs."""
    rng = random.Random(seed)
    count = max(3, min(8, count))

    if difficulty == "Adaptive":
        if mastery_score is None:
            target_diff = "Foundational"
        elif mastery_score < 56.0:
            target_diff = "Foundational"
        elif mastery_score < 75.0:
            target_diff = "Intermediate"
        else:
            target_diff = "Advanced"
    else:
        target_diff = difficulty

    questions: List[Question] = []

    def _find_matched_topic_key(name: str) -> Optional[str]:
        low = (name or "").lower()
        if name in STATIC_BANK or name in PARAMETRIC_BY_TOPIC:
            return name
        all_keys = list(dict.fromkeys(list(PARAMETRIC_BY_TOPIC.keys()) + list(STATIC_BANK.keys())))
        for key in all_keys:
            if key.lower() in low or low in key.lower():
                if len(low) >= 4:
                    return key
        # Token overlap match for unit titles like "Unit 2: Deadlocks and Synchronization"
        words = {w for w in low.replace(":", " ").replace("&", " ").replace(",", " ").split() if len(w) >= 4}
        best_key = None
        best_hits = 0
        for key in all_keys:
            kwords = {w for w in key.lower().replace(":", " ").replace("&", " ").split() if len(w) >= 4}
            hits = len(words & kwords)
            if hits > best_hits:
                best_hits = hits
                best_key = key
        return best_key if best_hits >= 1 else None

    matched_key = _find_matched_topic_key(topic_name)

    # 1. Include fresh parametric numerical problems when available for this topic
    param_funcs = PARAMETRIC_BY_TOPIC.get(matched_key, []) if matched_key else []
    for fn in param_funcs:
        if len(questions) < count:
            q = fn(rng)
            q["topic_name"] = topic_name
            q["subject_short"] = subject_short
            questions.append(q)

    # 2. Add curated conceptual questions prioritizing target difficulty
    static_items = list(STATIC_BANK.get(matched_key, [])) if matched_key else []
    diff_order = {
        "Foundational": ["Foundational", "Intermediate", "Advanced"],
        "Intermediate": ["Intermediate", "Foundational", "Advanced"],
        "Advanced": ["Advanced", "Intermediate", "Foundational"],
    }.get(target_diff, ["Intermediate", "Foundational", "Advanced"])

    static_items.sort(key=lambda item: diff_order.index(item[0]) if item[0] in diff_order else 2)
    for diff, prompt, opts, c_idx, hint, exp in static_items:
        if len(questions) >= count:
            break
        questions.append(_make_q(prompt, list(opts), c_idx, diff, hint, exp, rng, topic_name, subject_short))

    # 3. Extra parametric variant when available
    attempts = 0
    while len(questions) < count and param_funcs and attempts < 6:
        attempts += 1
        q = rng.choice(param_funcs)(rng)
        if q["prompt"] not in {x["prompt"] for x in questions}:
            q["topic_name"] = topic_name
            q["subject_short"] = subject_short
            questions.append(q)

    # 4. If custom syllabus topic has NO built-in MCQ bank match, generate honest self-check items
    quiz_mode = "mcq"
    if not questions:
        quiz_mode = "self_check"
        prompts = [
            (
                "Foundational",
                f"[Self-Check] Can you clearly define the core concepts of \"{topic_name}\" in your own words without checking notes?",
                [
                    "Yes — I can explain definitions and purpose clearly",
                    "Not yet — I still need to revise the basics",
                    "I mix up key terms or definitions",
                    "I haven't studied this topic yet",
                ],
                0,
                f"Try summarizing \"{topic_name}\" in 3 bullet points from memory.",
                f"If you chose anything other than 'Yes', start with Foundational notes and lecture summaries on {topic_name}.",
            ),
            (
                "Intermediate",
                f"[Self-Check] Can you solve a standard university exam problem on \"{topic_name}\" independently?",
                [
                    "Yes — I can solve standard problems step by step",
                    "Partially — I get stuck midway without hints",
                    "I only understand solved examples",
                    "No — I need guided practice first",
                ],
                0,
                f"Pick one past-paper question on \"{topic_name}\" and attempt it closed-book.",
                f"Working through 2–3 solved examples then attempting one unseen question closes this gap fastest.",
            ),
            (
                "Advanced",
                f"[Self-Check] Can you compare edge cases, formulas, or applications of \"{topic_name}\" with related units in {subject_short}?",
                [
                    "Yes — I know when and why to apply it",
                    "Not sure about exceptions or edge cases",
                    "I struggle connecting it to other units",
                    "Haven't practiced application problems yet",
                ],
                0,
                f"Draw a quick 1-page mind map linking \"{topic_name}\" to neighboring topics in {subject_short}.",
                f"Use the Study Plan tab for free NPTEL, YouTube, and MIT OCW resources targeted to {topic_name}.",
            ),
        ]
        for diff, pr, opts, c_idx, hint, exp in prompts[: min(count, len(prompts))]:
            questions.append(_make_q(pr, list(opts), c_idx, diff, hint, exp, rng, topic_name, subject_short))
    elif len(questions) < count and matched_key is None:
        pass
    elif len(questions) < count and (topic_name in STATIC_BANK or topic_name in PARAMETRIC_BY_TOPIC):
        other_topics = [t for t in STATIC_BANK.keys() if t != matched_key]
        rng.shuffle(other_topics)
        for ot in other_topics:
            if len(questions) >= count:
                break
            candidates = sorted(
                STATIC_BANK[ot],
                key=lambda item: diff_order.index(item[0]) if item[0] in diff_order else 2,
            )
            diff, prompt, opts, c_idx, hint, exp = candidates[0]
            questions.append(_make_q(prompt, list(opts), c_idx, diff, hint, exp, rng, ot, "Review"))

    questions.sort(
        key=lambda q: (
            0 if q["subject_short"] != "Review" else 1,
            diff_order.index(q["difficulty"]) if q["difficulty"] in diff_order else 2,
        )
    )
    for i, q in enumerate(questions, start=1):
        q["id"] = i

    return {
        "topic_name": topic_name,
        "subject_short": subject_short,
        "requested_mode": difficulty,
        "adaptive_difficulty": target_diff,
        "mastery_baseline": mastery_score,
        "quiz_mode": quiz_mode,
        "total_questions": len(questions),
        "questions": questions,
    }

