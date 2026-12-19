/*
   AutoDock Vina 1.2.7 WebAssembly pthread port: replaces src/lib/parallel.h.

   The original uses Boost.Thread to run Vina's parallel_for / parallel_iter on
   worker threads. Emscripten's libc++ provides std::thread when the module is
   built with -pthread, so the same task partitioning is implemented here with
   the standard library; Vina's algorithms are untouched.

   parallel_for<F, false> partitions indices statically (offset, stride);
   parallel_for<F, true> hands out indices dynamically. parallel_mc constructs
   its output container and generator per task, in task order, and merges in
   task order, so results do not depend on scheduling.
*/

#ifndef VINA_PARALLEL_H
#define VINA_PARALLEL_H

#include <vector>
#include <thread>
#include <atomic>
#include <mutex>
#include <exception>
#include <algorithm>

#include "common.h"

template<typename F, bool Sync = false>
struct parallel_for {
	explicit parallel_for(const F* f, sz num_threads)
		: m_f(f), m_num_threads(num_threads ? num_threads : 1) {}

	void run(sz size) {
		if (size == 0) return;
		const sz n = std::min<sz>(m_num_threads, size);
		std::vector<std::thread> threads;
		threads.reserve(n);
		std::mutex err_mutex;
		std::exception_ptr err;

		if (Sync) {
			std::atomic<sz> next(0);
			for (sz t = 0; t < n; ++t) {
				threads.emplace_back([&]() {
					try {
						for (;;) {
							const sz i = next.fetch_add(1);
							if (i >= size) break;
							(*m_f)(i);
						}
					} catch (...) {
						std::lock_guard<std::mutex> lk(err_mutex);
						if (!err) err = std::current_exception();
					}
				});
			}
		} else {
			for (sz t = 0; t < n; ++t) {
				threads.emplace_back([&, t]() {
					try {
						for (sz i = t; i < size; i += n) (*m_f)(i);
					} catch (...) {
						std::lock_guard<std::mutex> lk(err_mutex);
						if (!err) err = std::current_exception();
					}
				});
			}
		}

		for (auto& th : threads) th.join();
		if (err) std::rethrow_exception(err);
	}

private:
	const F* m_f;
	sz m_num_threads;
};

template<typename F, typename Container, typename Input, bool Sync = false>
struct parallel_iter {
	parallel_iter(const F* f, sz num_threads) : a(f), pf(&a, num_threads) {}

	void run(Container& v) {
		a.v = &v;
		pf.run(v.size());
	}

private:
	struct aux {
		const F* f;
		Container* v;
		explicit aux(const F* f) : f(f), v(NULL) {}
		void operator()(sz i) const {
			VINA_CHECK(v);
			(*f)((*v)[i]);
		}
	};
	aux a;
	parallel_for<aux, Sync> pf;
};

#endif
