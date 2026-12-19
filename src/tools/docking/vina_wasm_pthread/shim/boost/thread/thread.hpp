// AutoDock Vina 1.2.7 WebAssembly pthread port: vina.h reads
// boost::thread::hardware_concurrency() only when cpu <= 0.
#ifndef TCMS_VINA_SHIM_BOOST_THREAD_THREAD_HPP
#define TCMS_VINA_SHIM_BOOST_THREAD_THREAD_HPP
#include <thread>
#include <boost/thread/mutex.hpp>
namespace boost {
struct thread { static unsigned hardware_concurrency() { return std::thread::hardware_concurrency(); } };
}
#endif
