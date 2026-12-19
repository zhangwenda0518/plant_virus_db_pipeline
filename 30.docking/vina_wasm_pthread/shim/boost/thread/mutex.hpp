// AutoDock Vina 1.2.7 WebAssembly pthread port: boost::mutex as std::mutex
// (only Vina's parallel_progress uses it, around a counter).
#ifndef TCMS_VINA_SHIM_BOOST_THREAD_MUTEX_HPP
#define TCMS_VINA_SHIM_BOOST_THREAD_MUTEX_HPP
#include <mutex>
namespace boost {
struct mutex {
	std::mutex m;
	struct scoped_lock {
		explicit scoped_lock(mutex& x) : lk(x.m) {}
		std::unique_lock<std::mutex> lk;
	};
	void lock() { m.lock(); }
	void unlock() { m.unlock(); }
};
}
#endif
