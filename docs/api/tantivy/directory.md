---
title: tantivy.directory
---

# tantivy.directory

<main class="pdoc">
<section class="module-info">
                    

                        <div class="docstring"><p>The interface for storing an index somewhere other than local disk.</p>

<p>Pass any object with these methods as <code>path</code> to <code>Index</code>, <code>Index.open</code>,
<code>Index.exists</code> or <code>Index.is_compatible</code>, and tantivy reads and writes the
index through it. This is how a separate package can keep indexes in object
storage, a database, or anywhere else, without tantivy-py knowing about it.</p>

<p>These classes are <code>typing.Protocol</code> definitions for type checkers and
documentation: a directory does not need to inherit from them.</p>

<p>Paths are file names relative to the index's root, such as <code>meta.json</code> or
<code>0b1c....idx</code>. Names starting with a dot, such as <code>.managed.json</code> (the
list of files tantivy created, used to delete unused ones) and the lock
names, are tantivy's own bookkeeping and are written the same way.</p>

<p>Raise <code>FileNotFoundError</code> only when a file is definitely missing, and any
other exception when it cannot be told (a timeout, a permission error): a
file wrongly reported missing can make tantivy treat a whole index as
absent. Exceptions raised by these methods reach the caller as the
<code>__cause__</code> of the <code>ValueError</code> tantivy raises; <code>KeyboardInterrupt</code> and
<code>SystemExit</code> propagate as themselves.</p>

<p>When <code><a href="#FileWriter.close">FileWriter.close</a></code> or <code>atomic_write</code> returns, the data must be
durable and visible to every other process using the directory: tantivy has
no separate sync step for a directory object.</p>

<p>tantivy calls these methods from its own threads, often several at once, so
they must be thread-safe.</p>

<p>Methods added to this protocol in later releases will be optional, so a
directory written against this version keeps working.</p>

<h2 id="interpreter-shutdown">Interpreter shutdown</h2>

<p>At a normal interpreter exit (the end of the program, <code>sys.exit()</code>, or an
uncaught exception), tantivy-py, before Python finalises:</p>

<ol>
<li>waits, for up to 10 seconds, for reader reloads started by commits to
finish, cleanup included, and for any call into a directory in progress;</li>
<li>then stops tantivy's background threads from calling into Python, so
other background work still running (a merge, say) fails at its next
call, without publishing a commit;</li>
<li>then releases every lock still held through a directory, including the
writer lock of an <code>IndexWriter</code> that is still alive.</li>
</ol>

<p>No cleanup is possible if the process ends abnormally: <code>os._exit()</code>, a
signal such as SIGKILL, a crash, or a lost machine. A backend whose locks
outlive the process (for example a conditionally created object) needs its
own way to recover a lock whose holder died, such as a lease that expires or
a documented manual removal. Likewise <code>abort()</code> is not guaranteed to run,
so partial uploads may need the storage's own expiry.</p>
</div>

                        <input id="mod-directory-view-source" class="view-source-toggle-state" type="checkbox" aria-hidden="true" tabindex="-1">

                        <label class="view-source-button" for="mod-directory-view-source"><span>View Source</span></label>

                        <div class="pdoc-code codehilite"><pre><span></span><span id="L-1"><a href="#L-1"><span class="linenos">  1</span></a><span class="sd">"""The interface for storing an index somewhere other than local disk.</span>
</span><span id="L-2"><a href="#L-2"><span class="linenos">  2</span></a>
</span><span id="L-3"><a href="#L-3"><span class="linenos">  3</span></a><span class="sd">Pass any object with these methods as ``path`` to ``Index``, ``Index.open``,</span>
</span><span id="L-4"><a href="#L-4"><span class="linenos">  4</span></a><span class="sd">``Index.exists`` or ``Index.is_compatible``, and tantivy reads and writes the</span>
</span><span id="L-5"><a href="#L-5"><span class="linenos">  5</span></a><span class="sd">index through it. This is how a separate package can keep indexes in object</span>
</span><span id="L-6"><a href="#L-6"><span class="linenos">  6</span></a><span class="sd">storage, a database, or anywhere else, without tantivy-py knowing about it.</span>
</span><span id="L-7"><a href="#L-7"><span class="linenos">  7</span></a>
</span><span id="L-8"><a href="#L-8"><span class="linenos">  8</span></a><span class="sd">These classes are ``typing.Protocol`` definitions for type checkers and</span>
</span><span id="L-9"><a href="#L-9"><span class="linenos">  9</span></a><span class="sd">documentation: a directory does not need to inherit from them.</span>
</span><span id="L-10"><a href="#L-10"><span class="linenos"> 10</span></a>
</span><span id="L-11"><a href="#L-11"><span class="linenos"> 11</span></a><span class="sd">Paths are file names relative to the index's root, such as ``meta.json`` or</span>
</span><span id="L-12"><a href="#L-12"><span class="linenos"> 12</span></a><span class="sd">``0b1c....idx``. Names starting with a dot, such as ``.managed.json`` (the</span>
</span><span id="L-13"><a href="#L-13"><span class="linenos"> 13</span></a><span class="sd">list of files tantivy created, used to delete unused ones) and the lock</span>
</span><span id="L-14"><a href="#L-14"><span class="linenos"> 14</span></a><span class="sd">names, are tantivy's own bookkeeping and are written the same way.</span>
</span><span id="L-15"><a href="#L-15"><span class="linenos"> 15</span></a>
</span><span id="L-16"><a href="#L-16"><span class="linenos"> 16</span></a><span class="sd">Raise ``FileNotFoundError`` only when a file is definitely missing, and any</span>
</span><span id="L-17"><a href="#L-17"><span class="linenos"> 17</span></a><span class="sd">other exception when it cannot be told (a timeout, a permission error): a</span>
</span><span id="L-18"><a href="#L-18"><span class="linenos"> 18</span></a><span class="sd">file wrongly reported missing can make tantivy treat a whole index as</span>
</span><span id="L-19"><a href="#L-19"><span class="linenos"> 19</span></a><span class="sd">absent. Exceptions raised by these methods reach the caller as the</span>
</span><span id="L-20"><a href="#L-20"><span class="linenos"> 20</span></a><span class="sd">``__cause__`` of the ``ValueError`` tantivy raises; ``KeyboardInterrupt`` and</span>
</span><span id="L-21"><a href="#L-21"><span class="linenos"> 21</span></a><span class="sd">``SystemExit`` propagate as themselves.</span>
</span><span id="L-22"><a href="#L-22"><span class="linenos"> 22</span></a>
</span><span id="L-23"><a href="#L-23"><span class="linenos"> 23</span></a><span class="sd">When ``FileWriter.close`` or ``atomic_write`` returns, the data must be</span>
</span><span id="L-24"><a href="#L-24"><span class="linenos"> 24</span></a><span class="sd">durable and visible to every other process using the directory: tantivy has</span>
</span><span id="L-25"><a href="#L-25"><span class="linenos"> 25</span></a><span class="sd">no separate sync step for a directory object.</span>
</span><span id="L-26"><a href="#L-26"><span class="linenos"> 26</span></a>
</span><span id="L-27"><a href="#L-27"><span class="linenos"> 27</span></a><span class="sd">tantivy calls these methods from its own threads, often several at once, so</span>
</span><span id="L-28"><a href="#L-28"><span class="linenos"> 28</span></a><span class="sd">they must be thread-safe.</span>
</span><span id="L-29"><a href="#L-29"><span class="linenos"> 29</span></a>
</span><span id="L-30"><a href="#L-30"><span class="linenos"> 30</span></a><span class="sd">Methods added to this protocol in later releases will be optional, so a</span>
</span><span id="L-31"><a href="#L-31"><span class="linenos"> 31</span></a><span class="sd">directory written against this version keeps working.</span>
</span><span id="L-32"><a href="#L-32"><span class="linenos"> 32</span></a>
</span><span id="L-33"><a href="#L-33"><span class="linenos"> 33</span></a><span class="sd">Interpreter shutdown</span>
</span><span id="L-34"><a href="#L-34"><span class="linenos"> 34</span></a><span class="sd">--------------------</span>
</span><span id="L-35"><a href="#L-35"><span class="linenos"> 35</span></a><span class="sd">At a normal interpreter exit (the end of the program, ``sys.exit()``, or an</span>
</span><span id="L-36"><a href="#L-36"><span class="linenos"> 36</span></a><span class="sd">uncaught exception), tantivy-py, before Python finalises:</span>
</span><span id="L-37"><a href="#L-37"><span class="linenos"> 37</span></a>
</span><span id="L-38"><a href="#L-38"><span class="linenos"> 38</span></a><span class="sd">1. waits, for up to 10 seconds, for reader reloads started by commits to</span>
</span><span id="L-39"><a href="#L-39"><span class="linenos"> 39</span></a><span class="sd">   finish, cleanup included, and for any call into a directory in progress;</span>
</span><span id="L-40"><a href="#L-40"><span class="linenos"> 40</span></a><span class="sd">2. then stops tantivy's background threads from calling into Python, so</span>
</span><span id="L-41"><a href="#L-41"><span class="linenos"> 41</span></a><span class="sd">   other background work still running (a merge, say) fails at its next</span>
</span><span id="L-42"><a href="#L-42"><span class="linenos"> 42</span></a><span class="sd">   call, without publishing a commit;</span>
</span><span id="L-43"><a href="#L-43"><span class="linenos"> 43</span></a><span class="sd">3. then releases every lock still held through a directory, including the</span>
</span><span id="L-44"><a href="#L-44"><span class="linenos"> 44</span></a><span class="sd">   writer lock of an ``IndexWriter`` that is still alive.</span>
</span><span id="L-45"><a href="#L-45"><span class="linenos"> 45</span></a>
</span><span id="L-46"><a href="#L-46"><span class="linenos"> 46</span></a><span class="sd">No cleanup is possible if the process ends abnormally: ``os._exit()``, a</span>
</span><span id="L-47"><a href="#L-47"><span class="linenos"> 47</span></a><span class="sd">signal such as SIGKILL, a crash, or a lost machine. A backend whose locks</span>
</span><span id="L-48"><a href="#L-48"><span class="linenos"> 48</span></a><span class="sd">outlive the process (for example a conditionally created object) needs its</span>
</span><span id="L-49"><a href="#L-49"><span class="linenos"> 49</span></a><span class="sd">own way to recover a lock whose holder died, such as a lease that expires or</span>
</span><span id="L-50"><a href="#L-50"><span class="linenos"> 50</span></a><span class="sd">a documented manual removal. Likewise ``abort()`` is not guaranteed to run,</span>
</span><span id="L-51"><a href="#L-51"><span class="linenos"> 51</span></a><span class="sd">so partial uploads may need the storage's own expiry.</span>
</span><span id="L-52"><a href="#L-52"><span class="linenos"> 52</span></a><span class="sd">"""</span>
</span><span id="L-53"><a href="#L-53"><span class="linenos"> 53</span></a>
</span><span id="L-54"><a href="#L-54"><span class="linenos"> 54</span></a><span class="kn">from</span><span class="w"> </span><span class="nn">__future__</span><span class="w"> </span><span class="kn">import</span> <span class="n">annotations</span>
</span><span id="L-55"><a href="#L-55"><span class="linenos"> 55</span></a>
</span><span id="L-56"><a href="#L-56"><span class="linenos"> 56</span></a><span class="kn">from</span><span class="w"> </span><span class="nn">typing</span><span class="w"> </span><span class="kn">import</span> <span class="n">Optional</span><span class="p">,</span> <span class="n">Protocol</span><span class="p">,</span> <span class="n">runtime_checkable</span>
</span><span id="L-57"><a href="#L-57"><span class="linenos"> 57</span></a>
</span><span id="L-58"><a href="#L-58"><span class="linenos"> 58</span></a><span class="n">__all__</span> <span class="o">=</span> <span class="p">[</span><span class="s2">"Directory"</span><span class="p">,</span> <span class="s2">"DirectoryLock"</span><span class="p">,</span> <span class="s2">"FileReader"</span><span class="p">,</span> <span class="s2">"FileWriter"</span><span class="p">]</span>
</span><span id="L-59"><a href="#L-59"><span class="linenos"> 59</span></a>
</span><span id="L-60"><a href="#L-60"><span class="linenos"> 60</span></a>
</span><span id="L-61"><a href="#L-61"><span class="linenos"> 61</span></a><span class="nd">@runtime_checkable</span>
</span><span id="L-62"><a href="#L-62"><span class="linenos"> 62</span></a><span class="k">class</span><span class="w"> </span><span class="nc">FileReader</span><span class="p">(</span><span class="n">Protocol</span><span class="p">):</span>
</span><span id="L-63"><a href="#L-63"><span class="linenos"> 63</span></a><span class="w">    </span><span class="sd">"""An open file, returned by ``Directory.open_read``.</span>
</span><span id="L-64"><a href="#L-64"><span class="linenos"> 64</span></a>
</span><span id="L-65"><a href="#L-65"><span class="linenos"> 65</span></a><span class="sd">    tantivy keeps the reader for as long as it uses the file, which can be</span>
</span><span id="L-66"><a href="#L-66"><span class="linenos"> 66</span></a><span class="sd">    after the file is deleted or its name reused: a searcher opened before a</span>
</span><span id="L-67"><a href="#L-67"><span class="linenos"> 67</span></a><span class="sd">    merge keeps reading the segments it started with. So a reader must keep</span>
</span><span id="L-68"><a href="#L-68"><span class="linenos"> 68</span></a><span class="sd">    returning the same bytes for its whole life, whatever happens to the</span>
</span><span id="L-69"><a href="#L-69"><span class="linenos"> 69</span></a><span class="sd">    path. An in-memory directory can hold a reference to the immutable</span>
</span><span id="L-70"><a href="#L-70"><span class="linenos"> 70</span></a><span class="sd">    bytes; other backends can keep a file descriptor open or pin an object</span>
</span><span id="L-71"><a href="#L-71"><span class="linenos"> 71</span></a><span class="sd">    version.</span>
</span><span id="L-72"><a href="#L-72"><span class="linenos"> 72</span></a><span class="sd">    """</span>
</span><span id="L-73"><a href="#L-73"><span class="linenos"> 73</span></a>
</span><span id="L-74"><a href="#L-74"><span class="linenos"> 74</span></a>    <span class="k">def</span><span class="w"> </span><span class="nf">size</span><span class="p">(</span><span class="bp">self</span><span class="p">)</span> <span class="o">-&gt;</span> <span class="nb">int</span><span class="p">:</span>
</span><span id="L-75"><a href="#L-75"><span class="linenos"> 75</span></a><span class="w">        </span><span class="sd">"""Size of the file in bytes."""</span>
</span><span id="L-76"><a href="#L-76"><span class="linenos"> 76</span></a>
</span><span id="L-77"><a href="#L-77"><span class="linenos"> 77</span></a>    <span class="k">def</span><span class="w"> </span><span class="nf">read_range</span><span class="p">(</span><span class="bp">self</span><span class="p">,</span> <span class="n">start</span><span class="p">:</span> <span class="nb">int</span><span class="p">,</span> <span class="n">end</span><span class="p">:</span> <span class="nb">int</span><span class="p">)</span> <span class="o">-&gt;</span> <span class="nb">bytes</span><span class="p">:</span>
</span><span id="L-78"><a href="#L-78"><span class="linenos"> 78</span></a><span class="w">        </span><span class="sd">"""Bytes ``start`` to ``end`` (exclusive) of the file.</span>
</span><span id="L-79"><a href="#L-79"><span class="linenos"> 79</span></a>
</span><span id="L-80"><a href="#L-80"><span class="linenos"> 80</span></a><span class="sd">        Must return exactly ``end - start`` bytes. Searches make many small</span>
</span><span id="L-81"><a href="#L-81"><span class="linenos"> 81</span></a><span class="sd">        reads, so a directory over slow storage will usually want to cache</span>
</span><span id="L-82"><a href="#L-82"><span class="linenos"> 82</span></a><span class="sd">        them; index files never change once written, which makes caching</span>
</span><span id="L-83"><a href="#L-83"><span class="linenos"> 83</span></a><span class="sd">        safe. tantivy-py does no caching of its own.</span>
</span><span id="L-84"><a href="#L-84"><span class="linenos"> 84</span></a><span class="sd">        """</span>
</span><span id="L-85"><a href="#L-85"><span class="linenos"> 85</span></a>
</span><span id="L-86"><a href="#L-86"><span class="linenos"> 86</span></a>
</span><span id="L-87"><a href="#L-87"><span class="linenos"> 87</span></a><span class="nd">@runtime_checkable</span>
</span><span id="L-88"><a href="#L-88"><span class="linenos"> 88</span></a><span class="k">class</span><span class="w"> </span><span class="nc">FileWriter</span><span class="p">(</span><span class="n">Protocol</span><span class="p">):</span>
</span><span id="L-89"><a href="#L-89"><span class="linenos"> 89</span></a><span class="w">    </span><span class="sd">"""A file being written, returned by ``Directory.open_write``.</span>
</span><span id="L-90"><a href="#L-90"><span class="linenos"> 90</span></a>
</span><span id="L-91"><a href="#L-91"><span class="linenos"> 91</span></a><span class="sd">    The file must not become visible (to ``exists`` or ``open_read``) until</span>
</span><span id="L-92"><a href="#L-92"><span class="linenos"> 92</span></a><span class="sd">    ``close`` returns. Index files are written once and never modified</span>
</span><span id="L-93"><a href="#L-93"><span class="linenos"> 93</span></a><span class="sd">    afterwards.</span>
</span><span id="L-94"><a href="#L-94"><span class="linenos"> 94</span></a>
</span><span id="L-95"><a href="#L-95"><span class="linenos"> 95</span></a><span class="sd">    A writer may also have an ``abort()`` method, taking no arguments. If it</span>
</span><span id="L-96"><a href="#L-96"><span class="linenos"> 96</span></a><span class="sd">    does, tantivy calls it instead of ``close`` when it abandons the file,</span>
</span><span id="L-97"><a href="#L-97"><span class="linenos"> 97</span></a><span class="sd">    for example after an error or a failed ``write``, so the backend can</span>
</span><span id="L-98"><a href="#L-98"><span class="linenos"> 98</span></a><span class="sd">    discard the partial data. Without one, an abandoned file is simply never</span>
</span><span id="L-99"><a href="#L-99"><span class="linenos"> 99</span></a><span class="sd">    closed. It is not declared here, so that writers without it still match</span>
</span><span id="L-100"><a href="#L-100"><span class="linenos">100</span></a><span class="sd">    this protocol.</span>
</span><span id="L-101"><a href="#L-101"><span class="linenos">101</span></a><span class="sd">    """</span>
</span><span id="L-102"><a href="#L-102"><span class="linenos">102</span></a>
</span><span id="L-103"><a href="#L-103"><span class="linenos">103</span></a>    <span class="k">def</span><span class="w"> </span><span class="nf">write</span><span class="p">(</span><span class="bp">self</span><span class="p">,</span> <span class="n">data</span><span class="p">:</span> <span class="nb">bytes</span><span class="p">)</span> <span class="o">-&gt;</span> <span class="n">Optional</span><span class="p">[</span><span class="nb">int</span><span class="p">]:</span>
</span><span id="L-104"><a href="#L-104"><span class="linenos">104</span></a><span class="w">        </span><span class="sd">"""Append all of ``data``, a chunk of at most 1 MiB.</span>
</span><span id="L-105"><a href="#L-105"><span class="linenos">105</span></a>
</span><span id="L-106"><a href="#L-106"><span class="linenos">106</span></a><span class="sd">        Return None, or ``len(data)`` as a Python file object would. Anything</span>
</span><span id="L-107"><a href="#L-107"><span class="linenos">107</span></a><span class="sd">        else, including a shorter count, fails the write, and with it the</span>
</span><span id="L-108"><a href="#L-108"><span class="linenos">108</span></a><span class="sd">        commit; so does raising. A file with a failed write is never closed.</span>
</span><span id="L-109"><a href="#L-109"><span class="linenos">109</span></a><span class="sd">        """</span>
</span><span id="L-110"><a href="#L-110"><span class="linenos">110</span></a>
</span><span id="L-111"><a href="#L-111"><span class="linenos">111</span></a>    <span class="k">def</span><span class="w"> </span><span class="nf">close</span><span class="p">(</span><span class="bp">self</span><span class="p">)</span> <span class="o">-&gt;</span> <span class="kc">None</span><span class="p">:</span>
</span><span id="L-112"><a href="#L-112"><span class="linenos">112</span></a><span class="w">        </span><span class="sd">"""Finish the file and make it visible. Called at most once.</span>
</span><span id="L-113"><a href="#L-113"><span class="linenos">113</span></a>
</span><span id="L-114"><a href="#L-114"><span class="linenos">114</span></a><span class="sd">        If ``close`` raises, the commit fails with that error and tantivy</span>
</span><span id="L-115"><a href="#L-115"><span class="linenos">115</span></a><span class="sd">        does not call ``abort``: whatever ``close`` had started (finalising a</span>
</span><span id="L-116"><a href="#L-116"><span class="linenos">116</span></a><span class="sd">        multipart upload, say) is the backend's to clean up before raising.</span>
</span><span id="L-117"><a href="#L-117"><span class="linenos">117</span></a><span class="sd">        The file must not be left visible unless it is complete.</span>
</span><span id="L-118"><a href="#L-118"><span class="linenos">118</span></a><span class="sd">        """</span>
</span><span id="L-119"><a href="#L-119"><span class="linenos">119</span></a>
</span><span id="L-120"><a href="#L-120"><span class="linenos">120</span></a>
</span><span id="L-121"><a href="#L-121"><span class="linenos">121</span></a><span class="nd">@runtime_checkable</span>
</span><span id="L-122"><a href="#L-122"><span class="linenos">122</span></a><span class="k">class</span><span class="w"> </span><span class="nc">DirectoryLock</span><span class="p">(</span><span class="n">Protocol</span><span class="p">):</span>
</span><span id="L-123"><a href="#L-123"><span class="linenos">123</span></a><span class="w">    </span><span class="sd">"""A held lock, returned by ``Directory.acquire_lock``."""</span>
</span><span id="L-124"><a href="#L-124"><span class="linenos">124</span></a>
</span><span id="L-125"><a href="#L-125"><span class="linenos">125</span></a>    <span class="k">def</span><span class="w"> </span><span class="nf">release</span><span class="p">(</span><span class="bp">self</span><span class="p">)</span> <span class="o">-&gt;</span> <span class="kc">None</span><span class="p">:</span>
</span><span id="L-126"><a href="#L-126"><span class="linenos">126</span></a><span class="w">        </span><span class="sd">"""Release the lock. Called once, when tantivy no longer needs it.</span>
</span><span id="L-127"><a href="#L-127"><span class="linenos">127</span></a>
</span><span id="L-128"><a href="#L-128"><span class="linenos">128</span></a><span class="sd">        There is no caller to raise to: an exception is reported through</span>
</span><span id="L-129"><a href="#L-129"><span class="linenos">129</span></a><span class="sd">        ``sys.unraisablehook``, as for an error in ``__del__``, and the lock</span>
</span><span id="L-130"><a href="#L-130"><span class="linenos">130</span></a><span class="sd">        is not asked again.</span>
</span><span id="L-131"><a href="#L-131"><span class="linenos">131</span></a><span class="sd">        """</span>
</span><span id="L-132"><a href="#L-132"><span class="linenos">132</span></a>
</span><span id="L-133"><a href="#L-133"><span class="linenos">133</span></a>
</span><span id="L-134"><a href="#L-134"><span class="linenos">134</span></a><span class="nd">@runtime_checkable</span>
</span><span id="L-135"><a href="#L-135"><span class="linenos">135</span></a><span class="k">class</span><span class="w"> </span><span class="nc">Directory</span><span class="p">(</span><span class="n">Protocol</span><span class="p">):</span>
</span><span id="L-136"><a href="#L-136"><span class="linenos">136</span></a><span class="w">    </span><span class="sd">"""Storage for one index."""</span>
</span><span id="L-137"><a href="#L-137"><span class="linenos">137</span></a>
</span><span id="L-138"><a href="#L-138"><span class="linenos">138</span></a>    <span class="k">def</span><span class="w"> </span><span class="nf">open_read</span><span class="p">(</span><span class="bp">self</span><span class="p">,</span> <span class="n">path</span><span class="p">:</span> <span class="nb">str</span><span class="p">)</span> <span class="o">-&gt;</span> <span class="n">FileReader</span><span class="p">:</span>
</span><span id="L-139"><a href="#L-139"><span class="linenos">139</span></a><span class="w">        </span><span class="sd">"""Open a file for reading. Raises FileNotFoundError if missing."""</span>
</span><span id="L-140"><a href="#L-140"><span class="linenos">140</span></a>
</span><span id="L-141"><a href="#L-141"><span class="linenos">141</span></a>    <span class="k">def</span><span class="w"> </span><span class="nf">exists</span><span class="p">(</span><span class="bp">self</span><span class="p">,</span> <span class="n">path</span><span class="p">:</span> <span class="nb">str</span><span class="p">)</span> <span class="o">-&gt;</span> <span class="nb">bool</span><span class="p">:</span>
</span><span id="L-142"><a href="#L-142"><span class="linenos">142</span></a><span class="w">        </span><span class="sd">"""Whether the file exists.</span>
</span><span id="L-143"><a href="#L-143"><span class="linenos">143</span></a>
</span><span id="L-144"><a href="#L-144"><span class="linenos">144</span></a><span class="sd">        Return False only if the file is definitely absent, and raise on any</span>
</span><span id="L-145"><a href="#L-145"><span class="linenos">145</span></a><span class="sd">        error. ``Index(schema, path=directory)`` checks ``meta.json`` this</span>
</span><span id="L-146"><a href="#L-146"><span class="linenos">146</span></a><span class="sd">        way, and creates a new, empty index if it is reported missing.</span>
</span><span id="L-147"><a href="#L-147"><span class="linenos">147</span></a><span class="sd">        """</span>
</span><span id="L-148"><a href="#L-148"><span class="linenos">148</span></a>
</span><span id="L-149"><a href="#L-149"><span class="linenos">149</span></a>    <span class="k">def</span><span class="w"> </span><span class="nf">delete</span><span class="p">(</span><span class="bp">self</span><span class="p">,</span> <span class="n">path</span><span class="p">:</span> <span class="nb">str</span><span class="p">)</span> <span class="o">-&gt;</span> <span class="kc">None</span><span class="p">:</span>
</span><span id="L-150"><a href="#L-150"><span class="linenos">150</span></a><span class="w">        </span><span class="sd">"""Delete the file. Raises FileNotFoundError if it is missing."""</span>
</span><span id="L-151"><a href="#L-151"><span class="linenos">151</span></a>
</span><span id="L-152"><a href="#L-152"><span class="linenos">152</span></a>    <span class="k">def</span><span class="w"> </span><span class="nf">atomic_read</span><span class="p">(</span><span class="bp">self</span><span class="p">,</span> <span class="n">path</span><span class="p">:</span> <span class="nb">str</span><span class="p">)</span> <span class="o">-&gt;</span> <span class="nb">bytes</span><span class="p">:</span>
</span><span id="L-153"><a href="#L-153"><span class="linenos">153</span></a><span class="w">        </span><span class="sd">"""The whole file. Raises FileNotFoundError if it is missing.</span>
</span><span id="L-154"><a href="#L-154"><span class="linenos">154</span></a>
</span><span id="L-155"><a href="#L-155"><span class="linenos">155</span></a><span class="sd">        Used for small metadata files such as ``meta.json``.</span>
</span><span id="L-156"><a href="#L-156"><span class="linenos">156</span></a><span class="sd">        """</span>
</span><span id="L-157"><a href="#L-157"><span class="linenos">157</span></a>
</span><span id="L-158"><a href="#L-158"><span class="linenos">158</span></a>    <span class="k">def</span><span class="w"> </span><span class="nf">atomic_write</span><span class="p">(</span><span class="bp">self</span><span class="p">,</span> <span class="n">path</span><span class="p">:</span> <span class="nb">str</span><span class="p">,</span> <span class="n">data</span><span class="p">:</span> <span class="nb">bytes</span><span class="p">)</span> <span class="o">-&gt;</span> <span class="kc">None</span><span class="p">:</span>
</span><span id="L-159"><a href="#L-159"><span class="linenos">159</span></a><span class="w">        </span><span class="sd">"""Replace the file's contents atomically.</span>
</span><span id="L-160"><a href="#L-160"><span class="linenos">160</span></a>
</span><span id="L-161"><a href="#L-161"><span class="linenos">161</span></a><span class="sd">        A concurrent ``atomic_read`` must see either the old or the new</span>
</span><span id="L-162"><a href="#L-162"><span class="linenos">162</span></a><span class="sd">        contents, never a mix. Writing ``meta.json`` is how a commit becomes</span>
</span><span id="L-163"><a href="#L-163"><span class="linenos">163</span></a><span class="sd">        visible.</span>
</span><span id="L-164"><a href="#L-164"><span class="linenos">164</span></a><span class="sd">        """</span>
</span><span id="L-165"><a href="#L-165"><span class="linenos">165</span></a>
</span><span id="L-166"><a href="#L-166"><span class="linenos">166</span></a>    <span class="k">def</span><span class="w"> </span><span class="nf">open_write</span><span class="p">(</span><span class="bp">self</span><span class="p">,</span> <span class="n">path</span><span class="p">:</span> <span class="nb">str</span><span class="p">)</span> <span class="o">-&gt;</span> <span class="n">FileWriter</span><span class="p">:</span>
</span><span id="L-167"><a href="#L-167"><span class="linenos">167</span></a><span class="w">        </span><span class="sd">"""Start writing a new file.</span>
</span><span id="L-168"><a href="#L-168"><span class="linenos">168</span></a>
</span><span id="L-169"><a href="#L-169"><span class="linenos">169</span></a><span class="sd">        Raises FileExistsError if the file already exists. tantivy never</span>
</span><span id="L-170"><a href="#L-170"><span class="linenos">170</span></a><span class="sd">        intends to overwrite a file, so this only happens if something else</span>
</span><span id="L-171"><a href="#L-171"><span class="linenos">171</span></a><span class="sd">        wrote it.</span>
</span><span id="L-172"><a href="#L-172"><span class="linenos">172</span></a><span class="sd">        """</span>
</span><span id="L-173"><a href="#L-173"><span class="linenos">173</span></a>
</span><span id="L-174"><a href="#L-174"><span class="linenos">174</span></a>    <span class="k">def</span><span class="w"> </span><span class="nf">acquire_lock</span><span class="p">(</span><span class="bp">self</span><span class="p">,</span> <span class="n">path</span><span class="p">:</span> <span class="nb">str</span><span class="p">)</span> <span class="o">-&gt;</span> <span class="n">Optional</span><span class="p">[</span><span class="n">DirectoryLock</span><span class="p">]:</span>
</span><span id="L-175"><a href="#L-175"><span class="linenos">175</span></a><span class="w">        </span><span class="sd">"""Try to take the lock named ``path``, without waiting.</span>
</span><span id="L-176"><a href="#L-176"><span class="linenos">176</span></a>
</span><span id="L-177"><a href="#L-177"><span class="linenos">177</span></a><span class="sd">        Return a handle whose ``release()`` gives the lock up, or ``None`` if</span>
</span><span id="L-178"><a href="#L-178"><span class="linenos">178</span></a><span class="sd">        it is already held, including by this same process: locks are not</span>
</span><span id="L-179"><a href="#L-179"><span class="linenos">179</span></a><span class="sd">        reentrant. Locks must exclude other processes, and other machines if</span>
</span><span id="L-180"><a href="#L-180"><span class="linenos">180</span></a><span class="sd">        they share the storage (for example with a conditional create in</span>
</span><span id="L-181"><a href="#L-181"><span class="linenos">181</span></a><span class="sd">        object storage). tantivy uses two:</span>
</span><span id="L-182"><a href="#L-182"><span class="linenos">182</span></a>
</span><span id="L-183"><a href="#L-183"><span class="linenos">183</span></a><span class="sd">        - ``.tantivy-writer.lock``, held by an ``IndexWriter`` for its whole</span>
</span><span id="L-184"><a href="#L-184"><span class="linenos">184</span></a><span class="sd">          life. If it is held, ``Index.writer()`` fails straight away.</span>
</span><span id="L-185"><a href="#L-185"><span class="linenos">185</span></a><span class="sd">        - ``.tantivy-meta.lock``, held briefly while ``meta.json`` is read or</span>
</span><span id="L-186"><a href="#L-186"><span class="linenos">186</span></a><span class="sd">          replaced. tantivy retries this one for about 10 seconds before</span>
</span><span id="L-187"><a href="#L-187"><span class="linenos">187</span></a><span class="sd">          failing.</span>
</span><span id="L-188"><a href="#L-188"><span class="linenos">188</span></a><span class="sd">        """</span>
</span></pre></div>


            </section>
</main>

## Directory

<main class="pdoc">
<section id="Directory">
                            <input id="Directory-view-source" class="view-source-toggle-state" type="checkbox" aria-hidden="true" tabindex="-1">
<div class="attr class">
                    <div class="decorator decorator-runtime_checkable">@runtime_checkable</div>

    <span class="def">class</span>
    <span class="name">Directory</span><wbr>(<span class="base">typing.Protocol</span>):

                <label class="view-source-button" for="Directory-view-source"><span>View Source</span></label>

    </div>
    <a class="headerlink" href="#Directory"></a>
            <div class="pdoc-code codehilite"><pre><span></span><span id="Directory-135"><a href="#Directory-135"><span class="linenos">135</span></a><span class="nd">@runtime_checkable</span>
</span><span id="Directory-136"><a href="#Directory-136"><span class="linenos">136</span></a><span class="k">class</span><span class="w"> </span><span class="nc">Directory</span><span class="p">(</span><span class="n">Protocol</span><span class="p">):</span>
</span><span id="Directory-137"><a href="#Directory-137"><span class="linenos">137</span></a><span class="w">    </span><span class="sd">"""Storage for one index."""</span>
</span><span id="Directory-138"><a href="#Directory-138"><span class="linenos">138</span></a>
</span><span id="Directory-139"><a href="#Directory-139"><span class="linenos">139</span></a>    <span class="k">def</span><span class="w"> </span><span class="nf">open_read</span><span class="p">(</span><span class="bp">self</span><span class="p">,</span> <span class="n">path</span><span class="p">:</span> <span class="nb">str</span><span class="p">)</span> <span class="o">-&gt;</span> <span class="n">FileReader</span><span class="p">:</span>
</span><span id="Directory-140"><a href="#Directory-140"><span class="linenos">140</span></a><span class="w">        </span><span class="sd">"""Open a file for reading. Raises FileNotFoundError if missing."""</span>
</span><span id="Directory-141"><a href="#Directory-141"><span class="linenos">141</span></a>
</span><span id="Directory-142"><a href="#Directory-142"><span class="linenos">142</span></a>    <span class="k">def</span><span class="w"> </span><span class="nf">exists</span><span class="p">(</span><span class="bp">self</span><span class="p">,</span> <span class="n">path</span><span class="p">:</span> <span class="nb">str</span><span class="p">)</span> <span class="o">-&gt;</span> <span class="nb">bool</span><span class="p">:</span>
</span><span id="Directory-143"><a href="#Directory-143"><span class="linenos">143</span></a><span class="w">        </span><span class="sd">"""Whether the file exists.</span>
</span><span id="Directory-144"><a href="#Directory-144"><span class="linenos">144</span></a>
</span><span id="Directory-145"><a href="#Directory-145"><span class="linenos">145</span></a><span class="sd">        Return False only if the file is definitely absent, and raise on any</span>
</span><span id="Directory-146"><a href="#Directory-146"><span class="linenos">146</span></a><span class="sd">        error. ``Index(schema, path=directory)`` checks ``meta.json`` this</span>
</span><span id="Directory-147"><a href="#Directory-147"><span class="linenos">147</span></a><span class="sd">        way, and creates a new, empty index if it is reported missing.</span>
</span><span id="Directory-148"><a href="#Directory-148"><span class="linenos">148</span></a><span class="sd">        """</span>
</span><span id="Directory-149"><a href="#Directory-149"><span class="linenos">149</span></a>
</span><span id="Directory-150"><a href="#Directory-150"><span class="linenos">150</span></a>    <span class="k">def</span><span class="w"> </span><span class="nf">delete</span><span class="p">(</span><span class="bp">self</span><span class="p">,</span> <span class="n">path</span><span class="p">:</span> <span class="nb">str</span><span class="p">)</span> <span class="o">-&gt;</span> <span class="kc">None</span><span class="p">:</span>
</span><span id="Directory-151"><a href="#Directory-151"><span class="linenos">151</span></a><span class="w">        </span><span class="sd">"""Delete the file. Raises FileNotFoundError if it is missing."""</span>
</span><span id="Directory-152"><a href="#Directory-152"><span class="linenos">152</span></a>
</span><span id="Directory-153"><a href="#Directory-153"><span class="linenos">153</span></a>    <span class="k">def</span><span class="w"> </span><span class="nf">atomic_read</span><span class="p">(</span><span class="bp">self</span><span class="p">,</span> <span class="n">path</span><span class="p">:</span> <span class="nb">str</span><span class="p">)</span> <span class="o">-&gt;</span> <span class="nb">bytes</span><span class="p">:</span>
</span><span id="Directory-154"><a href="#Directory-154"><span class="linenos">154</span></a><span class="w">        </span><span class="sd">"""The whole file. Raises FileNotFoundError if it is missing.</span>
</span><span id="Directory-155"><a href="#Directory-155"><span class="linenos">155</span></a>
</span><span id="Directory-156"><a href="#Directory-156"><span class="linenos">156</span></a><span class="sd">        Used for small metadata files such as ``meta.json``.</span>
</span><span id="Directory-157"><a href="#Directory-157"><span class="linenos">157</span></a><span class="sd">        """</span>
</span><span id="Directory-158"><a href="#Directory-158"><span class="linenos">158</span></a>
</span><span id="Directory-159"><a href="#Directory-159"><span class="linenos">159</span></a>    <span class="k">def</span><span class="w"> </span><span class="nf">atomic_write</span><span class="p">(</span><span class="bp">self</span><span class="p">,</span> <span class="n">path</span><span class="p">:</span> <span class="nb">str</span><span class="p">,</span> <span class="n">data</span><span class="p">:</span> <span class="nb">bytes</span><span class="p">)</span> <span class="o">-&gt;</span> <span class="kc">None</span><span class="p">:</span>
</span><span id="Directory-160"><a href="#Directory-160"><span class="linenos">160</span></a><span class="w">        </span><span class="sd">"""Replace the file's contents atomically.</span>
</span><span id="Directory-161"><a href="#Directory-161"><span class="linenos">161</span></a>
</span><span id="Directory-162"><a href="#Directory-162"><span class="linenos">162</span></a><span class="sd">        A concurrent ``atomic_read`` must see either the old or the new</span>
</span><span id="Directory-163"><a href="#Directory-163"><span class="linenos">163</span></a><span class="sd">        contents, never a mix. Writing ``meta.json`` is how a commit becomes</span>
</span><span id="Directory-164"><a href="#Directory-164"><span class="linenos">164</span></a><span class="sd">        visible.</span>
</span><span id="Directory-165"><a href="#Directory-165"><span class="linenos">165</span></a><span class="sd">        """</span>
</span><span id="Directory-166"><a href="#Directory-166"><span class="linenos">166</span></a>
</span><span id="Directory-167"><a href="#Directory-167"><span class="linenos">167</span></a>    <span class="k">def</span><span class="w"> </span><span class="nf">open_write</span><span class="p">(</span><span class="bp">self</span><span class="p">,</span> <span class="n">path</span><span class="p">:</span> <span class="nb">str</span><span class="p">)</span> <span class="o">-&gt;</span> <span class="n">FileWriter</span><span class="p">:</span>
</span><span id="Directory-168"><a href="#Directory-168"><span class="linenos">168</span></a><span class="w">        </span><span class="sd">"""Start writing a new file.</span>
</span><span id="Directory-169"><a href="#Directory-169"><span class="linenos">169</span></a>
</span><span id="Directory-170"><a href="#Directory-170"><span class="linenos">170</span></a><span class="sd">        Raises FileExistsError if the file already exists. tantivy never</span>
</span><span id="Directory-171"><a href="#Directory-171"><span class="linenos">171</span></a><span class="sd">        intends to overwrite a file, so this only happens if something else</span>
</span><span id="Directory-172"><a href="#Directory-172"><span class="linenos">172</span></a><span class="sd">        wrote it.</span>
</span><span id="Directory-173"><a href="#Directory-173"><span class="linenos">173</span></a><span class="sd">        """</span>
</span><span id="Directory-174"><a href="#Directory-174"><span class="linenos">174</span></a>
</span><span id="Directory-175"><a href="#Directory-175"><span class="linenos">175</span></a>    <span class="k">def</span><span class="w"> </span><span class="nf">acquire_lock</span><span class="p">(</span><span class="bp">self</span><span class="p">,</span> <span class="n">path</span><span class="p">:</span> <span class="nb">str</span><span class="p">)</span> <span class="o">-&gt;</span> <span class="n">Optional</span><span class="p">[</span><span class="n">DirectoryLock</span><span class="p">]:</span>
</span><span id="Directory-176"><a href="#Directory-176"><span class="linenos">176</span></a><span class="w">        </span><span class="sd">"""Try to take the lock named ``path``, without waiting.</span>
</span><span id="Directory-177"><a href="#Directory-177"><span class="linenos">177</span></a>
</span><span id="Directory-178"><a href="#Directory-178"><span class="linenos">178</span></a><span class="sd">        Return a handle whose ``release()`` gives the lock up, or ``None`` if</span>
</span><span id="Directory-179"><a href="#Directory-179"><span class="linenos">179</span></a><span class="sd">        it is already held, including by this same process: locks are not</span>
</span><span id="Directory-180"><a href="#Directory-180"><span class="linenos">180</span></a><span class="sd">        reentrant. Locks must exclude other processes, and other machines if</span>
</span><span id="Directory-181"><a href="#Directory-181"><span class="linenos">181</span></a><span class="sd">        they share the storage (for example with a conditional create in</span>
</span><span id="Directory-182"><a href="#Directory-182"><span class="linenos">182</span></a><span class="sd">        object storage). tantivy uses two:</span>
</span><span id="Directory-183"><a href="#Directory-183"><span class="linenos">183</span></a>
</span><span id="Directory-184"><a href="#Directory-184"><span class="linenos">184</span></a><span class="sd">        - ``.tantivy-writer.lock``, held by an ``IndexWriter`` for its whole</span>
</span><span id="Directory-185"><a href="#Directory-185"><span class="linenos">185</span></a><span class="sd">          life. If it is held, ``Index.writer()`` fails straight away.</span>
</span><span id="Directory-186"><a href="#Directory-186"><span class="linenos">186</span></a><span class="sd">        - ``.tantivy-meta.lock``, held briefly while ``meta.json`` is read or</span>
</span><span id="Directory-187"><a href="#Directory-187"><span class="linenos">187</span></a><span class="sd">          replaced. tantivy retries this one for about 10 seconds before</span>
</span><span id="Directory-188"><a href="#Directory-188"><span class="linenos">188</span></a><span class="sd">          failing.</span>
</span><span id="Directory-189"><a href="#Directory-189"><span class="linenos">189</span></a><span class="sd">        """</span>
</span></pre></div>


            <div class="docstring"><p>Storage for one index.</p>
</div>


                            <div id="Directory.__init__" class="classattr">
                                        <input id="Directory.__init__-view-source" class="view-source-toggle-state" type="checkbox" aria-hidden="true" tabindex="-1">
<div class="attr function">
            
        <span class="name">Directory</span><span class="signature pdoc-code condensed">(<span class="param"><span class="o">*</span><span class="n">args</span>, </span><span class="param"><span class="o">**</span><span class="n">kwargs</span></span>)</span>

                <label class="view-source-button" for="Directory.__init__-view-source"><span>View Source</span></label>

    </div>
    <a class="headerlink" href="#Directory.__init__"></a>
            <div class="pdoc-code codehilite"><pre><span></span><span id="Directory.__init__-1968"><a href="#Directory.__init__-1968"><span class="linenos">1968</span></a><span class="k">def</span><span class="w"> </span><span class="nf">_no_init_or_replace_init</span><span class="p">(</span><span class="bp">self</span><span class="p">,</span> <span class="o">*</span><span class="n">args</span><span class="p">,</span> <span class="o">**</span><span class="n">kwargs</span><span class="p">):</span>
</span><span id="Directory.__init__-1969"><a href="#Directory.__init__-1969"><span class="linenos">1969</span></a>    <span class="bp">cls</span> <span class="o">=</span> <span class="nb">type</span><span class="p">(</span><span class="bp">self</span><span class="p">)</span>
</span><span id="Directory.__init__-1970"><a href="#Directory.__init__-1970"><span class="linenos">1970</span></a>
</span><span id="Directory.__init__-1971"><a href="#Directory.__init__-1971"><span class="linenos">1971</span></a>    <span class="k">if</span> <span class="bp">cls</span><span class="o">.</span><span class="n">_is_protocol</span><span class="p">:</span>
</span><span id="Directory.__init__-1972"><a href="#Directory.__init__-1972"><span class="linenos">1972</span></a>        <span class="k">raise</span> <span class="ne">TypeError</span><span class="p">(</span><span class="s1">'Protocols cannot be instantiated'</span><span class="p">)</span>
</span><span id="Directory.__init__-1973"><a href="#Directory.__init__-1973"><span class="linenos">1973</span></a>
</span><span id="Directory.__init__-1974"><a href="#Directory.__init__-1974"><span class="linenos">1974</span></a>    <span class="c1"># Already using a custom `__init__`. No need to calculate correct</span>
</span><span id="Directory.__init__-1975"><a href="#Directory.__init__-1975"><span class="linenos">1975</span></a>    <span class="c1"># `__init__` to call. This can lead to RecursionError. See bpo-45121.</span>
</span><span id="Directory.__init__-1976"><a href="#Directory.__init__-1976"><span class="linenos">1976</span></a>    <span class="k">if</span> <span class="bp">cls</span><span class="o">.</span><span class="fm">__init__</span> <span class="ow">is</span> <span class="ow">not</span> <span class="n">_no_init_or_replace_init</span><span class="p">:</span>
</span><span id="Directory.__init__-1977"><a href="#Directory.__init__-1977"><span class="linenos">1977</span></a>        <span class="k">return</span>
</span><span id="Directory.__init__-1978"><a href="#Directory.__init__-1978"><span class="linenos">1978</span></a>
</span><span id="Directory.__init__-1979"><a href="#Directory.__init__-1979"><span class="linenos">1979</span></a>    <span class="c1"># Initially, `__init__` of a protocol subclass is set to `_no_init_or_replace_init`.</span>
</span><span id="Directory.__init__-1980"><a href="#Directory.__init__-1980"><span class="linenos">1980</span></a>    <span class="c1"># The first instantiation of the subclass will call `_no_init_or_replace_init` which</span>
</span><span id="Directory.__init__-1981"><a href="#Directory.__init__-1981"><span class="linenos">1981</span></a>    <span class="c1"># searches for a proper new `__init__` in the MRO. The new `__init__`</span>
</span><span id="Directory.__init__-1982"><a href="#Directory.__init__-1982"><span class="linenos">1982</span></a>    <span class="c1"># replaces the subclass' old `__init__` (ie `_no_init_or_replace_init`). Subsequent</span>
</span><span id="Directory.__init__-1983"><a href="#Directory.__init__-1983"><span class="linenos">1983</span></a>    <span class="c1"># instantiation of the protocol subclass will thus use the new</span>
</span><span id="Directory.__init__-1984"><a href="#Directory.__init__-1984"><span class="linenos">1984</span></a>    <span class="c1"># `__init__` and no longer call `_no_init_or_replace_init`.</span>
</span><span id="Directory.__init__-1985"><a href="#Directory.__init__-1985"><span class="linenos">1985</span></a>    <span class="k">for</span> <span class="n">base</span> <span class="ow">in</span> <span class="bp">cls</span><span class="o">.</span><span class="vm">__mro__</span><span class="p">:</span>
</span><span id="Directory.__init__-1986"><a href="#Directory.__init__-1986"><span class="linenos">1986</span></a>        <span class="n">init</span> <span class="o">=</span> <span class="n">base</span><span class="o">.</span><span class="vm">__dict__</span><span class="o">.</span><span class="n">get</span><span class="p">(</span><span class="s1">'__init__'</span><span class="p">,</span> <span class="n">_no_init_or_replace_init</span><span class="p">)</span>
</span><span id="Directory.__init__-1987"><a href="#Directory.__init__-1987"><span class="linenos">1987</span></a>        <span class="k">if</span> <span class="n">init</span> <span class="ow">is</span> <span class="ow">not</span> <span class="n">_no_init_or_replace_init</span><span class="p">:</span>
</span><span id="Directory.__init__-1988"><a href="#Directory.__init__-1988"><span class="linenos">1988</span></a>            <span class="bp">cls</span><span class="o">.</span><span class="fm">__init__</span> <span class="o">=</span> <span class="n">init</span>
</span><span id="Directory.__init__-1989"><a href="#Directory.__init__-1989"><span class="linenos">1989</span></a>            <span class="k">break</span>
</span><span id="Directory.__init__-1990"><a href="#Directory.__init__-1990"><span class="linenos">1990</span></a>    <span class="k">else</span><span class="p">:</span>
</span><span id="Directory.__init__-1991"><a href="#Directory.__init__-1991"><span class="linenos">1991</span></a>        <span class="c1"># should not happen</span>
</span><span id="Directory.__init__-1992"><a href="#Directory.__init__-1992"><span class="linenos">1992</span></a>        <span class="bp">cls</span><span class="o">.</span><span class="fm">__init__</span> <span class="o">=</span> <span class="nb">object</span><span class="o">.</span><span class="fm">__init__</span>
</span><span id="Directory.__init__-1993"><a href="#Directory.__init__-1993"><span class="linenos">1993</span></a>
</span><span id="Directory.__init__-1994"><a href="#Directory.__init__-1994"><span class="linenos">1994</span></a>    <span class="bp">cls</span><span class="o">.</span><span class="fm">__init__</span><span class="p">(</span><span class="bp">self</span><span class="p">,</span> <span class="o">*</span><span class="n">args</span><span class="p">,</span> <span class="o">**</span><span class="n">kwargs</span><span class="p">)</span>
</span></pre></div>


    

                            </div>
                            <div id="Directory.acquire_lock" class="classattr">
                                        <input id="Directory.acquire_lock-view-source" class="view-source-toggle-state" type="checkbox" aria-hidden="true" tabindex="-1">
<div class="attr function">
            
        <span class="def">def</span>
        <span class="name">acquire_lock</span><span class="signature pdoc-code condensed">(<span class="param"><span class="bp">self</span>, </span><span class="param"><span class="n">path</span><span class="p">:</span> <span class="nb">str</span></span><span class="return-annotation">) -> <span class="n">Optional</span><span class="p">[</span><span class="n"><a href="#DirectoryLock">DirectoryLock</a></span><span class="p">]</span>:</span></span>

                <label class="view-source-button" for="Directory.acquire_lock-view-source"><span>View Source</span></label>

    </div>
    <a class="headerlink" href="#Directory.acquire_lock"></a>
            <div class="pdoc-code codehilite"><pre><span></span><span id="Directory.acquire_lock-175"><a href="#Directory.acquire_lock-175"><span class="linenos">175</span></a>    <span class="k">def</span><span class="w"> </span><span class="nf">acquire_lock</span><span class="p">(</span><span class="bp">self</span><span class="p">,</span> <span class="n">path</span><span class="p">:</span> <span class="nb">str</span><span class="p">)</span> <span class="o">-&gt;</span> <span class="n">Optional</span><span class="p">[</span><span class="n">DirectoryLock</span><span class="p">]:</span>
</span><span id="Directory.acquire_lock-176"><a href="#Directory.acquire_lock-176"><span class="linenos">176</span></a><span class="w">        </span><span class="sd">"""Try to take the lock named ``path``, without waiting.</span>
</span><span id="Directory.acquire_lock-177"><a href="#Directory.acquire_lock-177"><span class="linenos">177</span></a>
</span><span id="Directory.acquire_lock-178"><a href="#Directory.acquire_lock-178"><span class="linenos">178</span></a><span class="sd">        Return a handle whose ``release()`` gives the lock up, or ``None`` if</span>
</span><span id="Directory.acquire_lock-179"><a href="#Directory.acquire_lock-179"><span class="linenos">179</span></a><span class="sd">        it is already held, including by this same process: locks are not</span>
</span><span id="Directory.acquire_lock-180"><a href="#Directory.acquire_lock-180"><span class="linenos">180</span></a><span class="sd">        reentrant. Locks must exclude other processes, and other machines if</span>
</span><span id="Directory.acquire_lock-181"><a href="#Directory.acquire_lock-181"><span class="linenos">181</span></a><span class="sd">        they share the storage (for example with a conditional create in</span>
</span><span id="Directory.acquire_lock-182"><a href="#Directory.acquire_lock-182"><span class="linenos">182</span></a><span class="sd">        object storage). tantivy uses two:</span>
</span><span id="Directory.acquire_lock-183"><a href="#Directory.acquire_lock-183"><span class="linenos">183</span></a>
</span><span id="Directory.acquire_lock-184"><a href="#Directory.acquire_lock-184"><span class="linenos">184</span></a><span class="sd">        - ``.tantivy-writer.lock``, held by an ``IndexWriter`` for its whole</span>
</span><span id="Directory.acquire_lock-185"><a href="#Directory.acquire_lock-185"><span class="linenos">185</span></a><span class="sd">          life. If it is held, ``Index.writer()`` fails straight away.</span>
</span><span id="Directory.acquire_lock-186"><a href="#Directory.acquire_lock-186"><span class="linenos">186</span></a><span class="sd">        - ``.tantivy-meta.lock``, held briefly while ``meta.json`` is read or</span>
</span><span id="Directory.acquire_lock-187"><a href="#Directory.acquire_lock-187"><span class="linenos">187</span></a><span class="sd">          replaced. tantivy retries this one for about 10 seconds before</span>
</span><span id="Directory.acquire_lock-188"><a href="#Directory.acquire_lock-188"><span class="linenos">188</span></a><span class="sd">          failing.</span>
</span><span id="Directory.acquire_lock-189"><a href="#Directory.acquire_lock-189"><span class="linenos">189</span></a><span class="sd">        """</span>
</span></pre></div>


            <div class="docstring"><p>Try to take the lock named <code>path</code>, without waiting.</p>

<p>Return a handle whose <code>release()</code> gives the lock up, or <code>None</code> if
it is already held, including by this same process: locks are not
reentrant. Locks must exclude other processes, and other machines if
they share the storage (for example with a conditional create in
object storage). tantivy uses two:</p>

<ul>
<li><code><a href="tantivy.html">tantivy.tantivy</a>-writer.lock</code>, held by an <code>IndexWriter</code> for its whole
life. If it is held, <code>Index.writer()</code> fails straight away.</li>
<li><code><a href="tantivy.html">tantivy.tantivy</a>-meta.lock</code>, held briefly while <code>meta.json</code> is read or
replaced. tantivy retries this one for about 10 seconds before
failing.</li>
</ul>
</div>


                            </div>
                            <div id="Directory.atomic_read" class="classattr">
                                        <input id="Directory.atomic_read-view-source" class="view-source-toggle-state" type="checkbox" aria-hidden="true" tabindex="-1">
<div class="attr function">
            
        <span class="def">def</span>
        <span class="name">atomic_read</span><span class="signature pdoc-code condensed">(<span class="param"><span class="bp">self</span>, </span><span class="param"><span class="n">path</span><span class="p">:</span> <span class="nb">str</span></span><span class="return-annotation">) -> <span class="nb">bytes</span>:</span></span>

                <label class="view-source-button" for="Directory.atomic_read-view-source"><span>View Source</span></label>

    </div>
    <a class="headerlink" href="#Directory.atomic_read"></a>
            <div class="pdoc-code codehilite"><pre><span></span><span id="Directory.atomic_read-153"><a href="#Directory.atomic_read-153"><span class="linenos">153</span></a>    <span class="k">def</span><span class="w"> </span><span class="nf">atomic_read</span><span class="p">(</span><span class="bp">self</span><span class="p">,</span> <span class="n">path</span><span class="p">:</span> <span class="nb">str</span><span class="p">)</span> <span class="o">-&gt;</span> <span class="nb">bytes</span><span class="p">:</span>
</span><span id="Directory.atomic_read-154"><a href="#Directory.atomic_read-154"><span class="linenos">154</span></a><span class="w">        </span><span class="sd">"""The whole file. Raises FileNotFoundError if it is missing.</span>
</span><span id="Directory.atomic_read-155"><a href="#Directory.atomic_read-155"><span class="linenos">155</span></a>
</span><span id="Directory.atomic_read-156"><a href="#Directory.atomic_read-156"><span class="linenos">156</span></a><span class="sd">        Used for small metadata files such as ``meta.json``.</span>
</span><span id="Directory.atomic_read-157"><a href="#Directory.atomic_read-157"><span class="linenos">157</span></a><span class="sd">        """</span>
</span></pre></div>


            <div class="docstring"><p>The whole file. Raises FileNotFoundError if it is missing.</p>

<p>Used for small metadata files such as <code>meta.json</code>.</p>
</div>


                            </div>
                            <div id="Directory.atomic_write" class="classattr">
                                        <input id="Directory.atomic_write-view-source" class="view-source-toggle-state" type="checkbox" aria-hidden="true" tabindex="-1">
<div class="attr function">
            
        <span class="def">def</span>
        <span class="name">atomic_write</span><span class="signature pdoc-code condensed">(<span class="param"><span class="bp">self</span>, </span><span class="param"><span class="n">path</span><span class="p">:</span> <span class="nb">str</span>, </span><span class="param"><span class="n">data</span><span class="p">:</span> <span class="nb">bytes</span></span><span class="return-annotation">) -> <span class="kc">None</span>:</span></span>

                <label class="view-source-button" for="Directory.atomic_write-view-source"><span>View Source</span></label>

    </div>
    <a class="headerlink" href="#Directory.atomic_write"></a>
            <div class="pdoc-code codehilite"><pre><span></span><span id="Directory.atomic_write-159"><a href="#Directory.atomic_write-159"><span class="linenos">159</span></a>    <span class="k">def</span><span class="w"> </span><span class="nf">atomic_write</span><span class="p">(</span><span class="bp">self</span><span class="p">,</span> <span class="n">path</span><span class="p">:</span> <span class="nb">str</span><span class="p">,</span> <span class="n">data</span><span class="p">:</span> <span class="nb">bytes</span><span class="p">)</span> <span class="o">-&gt;</span> <span class="kc">None</span><span class="p">:</span>
</span><span id="Directory.atomic_write-160"><a href="#Directory.atomic_write-160"><span class="linenos">160</span></a><span class="w">        </span><span class="sd">"""Replace the file's contents atomically.</span>
</span><span id="Directory.atomic_write-161"><a href="#Directory.atomic_write-161"><span class="linenos">161</span></a>
</span><span id="Directory.atomic_write-162"><a href="#Directory.atomic_write-162"><span class="linenos">162</span></a><span class="sd">        A concurrent ``atomic_read`` must see either the old or the new</span>
</span><span id="Directory.atomic_write-163"><a href="#Directory.atomic_write-163"><span class="linenos">163</span></a><span class="sd">        contents, never a mix. Writing ``meta.json`` is how a commit becomes</span>
</span><span id="Directory.atomic_write-164"><a href="#Directory.atomic_write-164"><span class="linenos">164</span></a><span class="sd">        visible.</span>
</span><span id="Directory.atomic_write-165"><a href="#Directory.atomic_write-165"><span class="linenos">165</span></a><span class="sd">        """</span>
</span></pre></div>


            <div class="docstring"><p>Replace the file's contents atomically.</p>

<p>A concurrent <code><a href="#Directory.atomic_read">atomic_read</a></code> must see either the old or the new
contents, never a mix. Writing <code>meta.json</code> is how a commit becomes
visible.</p>
</div>


                            </div>
                            <div id="Directory.delete" class="classattr">
                                        <input id="Directory.delete-view-source" class="view-source-toggle-state" type="checkbox" aria-hidden="true" tabindex="-1">
<div class="attr function">
            
        <span class="def">def</span>
        <span class="name">delete</span><span class="signature pdoc-code condensed">(<span class="param"><span class="bp">self</span>, </span><span class="param"><span class="n">path</span><span class="p">:</span> <span class="nb">str</span></span><span class="return-annotation">) -> <span class="kc">None</span>:</span></span>

                <label class="view-source-button" for="Directory.delete-view-source"><span>View Source</span></label>

    </div>
    <a class="headerlink" href="#Directory.delete"></a>
            <div class="pdoc-code codehilite"><pre><span></span><span id="Directory.delete-150"><a href="#Directory.delete-150"><span class="linenos">150</span></a>    <span class="k">def</span><span class="w"> </span><span class="nf">delete</span><span class="p">(</span><span class="bp">self</span><span class="p">,</span> <span class="n">path</span><span class="p">:</span> <span class="nb">str</span><span class="p">)</span> <span class="o">-&gt;</span> <span class="kc">None</span><span class="p">:</span>
</span><span id="Directory.delete-151"><a href="#Directory.delete-151"><span class="linenos">151</span></a><span class="w">        </span><span class="sd">"""Delete the file. Raises FileNotFoundError if it is missing."""</span>
</span></pre></div>


            <div class="docstring"><p>Delete the file. Raises FileNotFoundError if it is missing.</p>
</div>


                            </div>
                            <div id="Directory.exists" class="classattr">
                                        <input id="Directory.exists-view-source" class="view-source-toggle-state" type="checkbox" aria-hidden="true" tabindex="-1">
<div class="attr function">
            
        <span class="def">def</span>
        <span class="name">exists</span><span class="signature pdoc-code condensed">(<span class="param"><span class="bp">self</span>, </span><span class="param"><span class="n">path</span><span class="p">:</span> <span class="nb">str</span></span><span class="return-annotation">) -> <span class="nb">bool</span>:</span></span>

                <label class="view-source-button" for="Directory.exists-view-source"><span>View Source</span></label>

    </div>
    <a class="headerlink" href="#Directory.exists"></a>
            <div class="pdoc-code codehilite"><pre><span></span><span id="Directory.exists-142"><a href="#Directory.exists-142"><span class="linenos">142</span></a>    <span class="k">def</span><span class="w"> </span><span class="nf">exists</span><span class="p">(</span><span class="bp">self</span><span class="p">,</span> <span class="n">path</span><span class="p">:</span> <span class="nb">str</span><span class="p">)</span> <span class="o">-&gt;</span> <span class="nb">bool</span><span class="p">:</span>
</span><span id="Directory.exists-143"><a href="#Directory.exists-143"><span class="linenos">143</span></a><span class="w">        </span><span class="sd">"""Whether the file exists.</span>
</span><span id="Directory.exists-144"><a href="#Directory.exists-144"><span class="linenos">144</span></a>
</span><span id="Directory.exists-145"><a href="#Directory.exists-145"><span class="linenos">145</span></a><span class="sd">        Return False only if the file is definitely absent, and raise on any</span>
</span><span id="Directory.exists-146"><a href="#Directory.exists-146"><span class="linenos">146</span></a><span class="sd">        error. ``Index(schema, path=directory)`` checks ``meta.json`` this</span>
</span><span id="Directory.exists-147"><a href="#Directory.exists-147"><span class="linenos">147</span></a><span class="sd">        way, and creates a new, empty index if it is reported missing.</span>
</span><span id="Directory.exists-148"><a href="#Directory.exists-148"><span class="linenos">148</span></a><span class="sd">        """</span>
</span></pre></div>


            <div class="docstring"><p>Whether the file exists.</p>

<p>Return False only if the file is definitely absent, and raise on any
error. <code>Index(schema, path=directory)</code> checks <code>meta.json</code> this
way, and creates a new, empty index if it is reported missing.</p>
</div>


                            </div>
                            <div id="Directory.open_read" class="classattr">
                                        <input id="Directory.open_read-view-source" class="view-source-toggle-state" type="checkbox" aria-hidden="true" tabindex="-1">
<div class="attr function">
            
        <span class="def">def</span>
        <span class="name">open_read</span><span class="signature pdoc-code condensed">(<span class="param"><span class="bp">self</span>, </span><span class="param"><span class="n">path</span><span class="p">:</span> <span class="nb">str</span></span><span class="return-annotation">) -> <span class="n"><a href="#FileReader">FileReader</a></span>:</span></span>

                <label class="view-source-button" for="Directory.open_read-view-source"><span>View Source</span></label>

    </div>
    <a class="headerlink" href="#Directory.open_read"></a>
            <div class="pdoc-code codehilite"><pre><span></span><span id="Directory.open_read-139"><a href="#Directory.open_read-139"><span class="linenos">139</span></a>    <span class="k">def</span><span class="w"> </span><span class="nf">open_read</span><span class="p">(</span><span class="bp">self</span><span class="p">,</span> <span class="n">path</span><span class="p">:</span> <span class="nb">str</span><span class="p">)</span> <span class="o">-&gt;</span> <span class="n">FileReader</span><span class="p">:</span>
</span><span id="Directory.open_read-140"><a href="#Directory.open_read-140"><span class="linenos">140</span></a><span class="w">        </span><span class="sd">"""Open a file for reading. Raises FileNotFoundError if missing."""</span>
</span></pre></div>


            <div class="docstring"><p>Open a file for reading. Raises FileNotFoundError if missing.</p>
</div>


                            </div>
                            <div id="Directory.open_write" class="classattr">
                                        <input id="Directory.open_write-view-source" class="view-source-toggle-state" type="checkbox" aria-hidden="true" tabindex="-1">
<div class="attr function">
            
        <span class="def">def</span>
        <span class="name">open_write</span><span class="signature pdoc-code condensed">(<span class="param"><span class="bp">self</span>, </span><span class="param"><span class="n">path</span><span class="p">:</span> <span class="nb">str</span></span><span class="return-annotation">) -> <span class="n"><a href="#FileWriter">FileWriter</a></span>:</span></span>

                <label class="view-source-button" for="Directory.open_write-view-source"><span>View Source</span></label>

    </div>
    <a class="headerlink" href="#Directory.open_write"></a>
            <div class="pdoc-code codehilite"><pre><span></span><span id="Directory.open_write-167"><a href="#Directory.open_write-167"><span class="linenos">167</span></a>    <span class="k">def</span><span class="w"> </span><span class="nf">open_write</span><span class="p">(</span><span class="bp">self</span><span class="p">,</span> <span class="n">path</span><span class="p">:</span> <span class="nb">str</span><span class="p">)</span> <span class="o">-&gt;</span> <span class="n">FileWriter</span><span class="p">:</span>
</span><span id="Directory.open_write-168"><a href="#Directory.open_write-168"><span class="linenos">168</span></a><span class="w">        </span><span class="sd">"""Start writing a new file.</span>
</span><span id="Directory.open_write-169"><a href="#Directory.open_write-169"><span class="linenos">169</span></a>
</span><span id="Directory.open_write-170"><a href="#Directory.open_write-170"><span class="linenos">170</span></a><span class="sd">        Raises FileExistsError if the file already exists. tantivy never</span>
</span><span id="Directory.open_write-171"><a href="#Directory.open_write-171"><span class="linenos">171</span></a><span class="sd">        intends to overwrite a file, so this only happens if something else</span>
</span><span id="Directory.open_write-172"><a href="#Directory.open_write-172"><span class="linenos">172</span></a><span class="sd">        wrote it.</span>
</span><span id="Directory.open_write-173"><a href="#Directory.open_write-173"><span class="linenos">173</span></a><span class="sd">        """</span>
</span></pre></div>


            <div class="docstring"><p>Start writing a new file.</p>

<p>Raises FileExistsError if the file already exists. tantivy never
intends to overwrite a file, so this only happens if something else
wrote it.</p>
</div>


                            </div>
                </section>
</main>

## DirectoryLock

<main class="pdoc">
<section id="DirectoryLock">
                            <input id="DirectoryLock-view-source" class="view-source-toggle-state" type="checkbox" aria-hidden="true" tabindex="-1">
<div class="attr class">
                    <div class="decorator decorator-runtime_checkable">@runtime_checkable</div>

    <span class="def">class</span>
    <span class="name">DirectoryLock</span><wbr>(<span class="base">typing.Protocol</span>):

                <label class="view-source-button" for="DirectoryLock-view-source"><span>View Source</span></label>

    </div>
    <a class="headerlink" href="#DirectoryLock"></a>
            <div class="pdoc-code codehilite"><pre><span></span><span id="DirectoryLock-122"><a href="#DirectoryLock-122"><span class="linenos">122</span></a><span class="nd">@runtime_checkable</span>
</span><span id="DirectoryLock-123"><a href="#DirectoryLock-123"><span class="linenos">123</span></a><span class="k">class</span><span class="w"> </span><span class="nc">DirectoryLock</span><span class="p">(</span><span class="n">Protocol</span><span class="p">):</span>
</span><span id="DirectoryLock-124"><a href="#DirectoryLock-124"><span class="linenos">124</span></a><span class="w">    </span><span class="sd">"""A held lock, returned by ``Directory.acquire_lock``."""</span>
</span><span id="DirectoryLock-125"><a href="#DirectoryLock-125"><span class="linenos">125</span></a>
</span><span id="DirectoryLock-126"><a href="#DirectoryLock-126"><span class="linenos">126</span></a>    <span class="k">def</span><span class="w"> </span><span class="nf">release</span><span class="p">(</span><span class="bp">self</span><span class="p">)</span> <span class="o">-&gt;</span> <span class="kc">None</span><span class="p">:</span>
</span><span id="DirectoryLock-127"><a href="#DirectoryLock-127"><span class="linenos">127</span></a><span class="w">        </span><span class="sd">"""Release the lock. Called once, when tantivy no longer needs it.</span>
</span><span id="DirectoryLock-128"><a href="#DirectoryLock-128"><span class="linenos">128</span></a>
</span><span id="DirectoryLock-129"><a href="#DirectoryLock-129"><span class="linenos">129</span></a><span class="sd">        There is no caller to raise to: an exception is reported through</span>
</span><span id="DirectoryLock-130"><a href="#DirectoryLock-130"><span class="linenos">130</span></a><span class="sd">        ``sys.unraisablehook``, as for an error in ``__del__``, and the lock</span>
</span><span id="DirectoryLock-131"><a href="#DirectoryLock-131"><span class="linenos">131</span></a><span class="sd">        is not asked again.</span>
</span><span id="DirectoryLock-132"><a href="#DirectoryLock-132"><span class="linenos">132</span></a><span class="sd">        """</span>
</span></pre></div>


            <div class="docstring"><p>A held lock, returned by <code><a href="#Directory.acquire_lock">Directory.acquire_lock</a></code>.</p>
</div>


                            <div id="DirectoryLock.__init__" class="classattr">
                                        <input id="DirectoryLock.__init__-view-source" class="view-source-toggle-state" type="checkbox" aria-hidden="true" tabindex="-1">
<div class="attr function">
            
        <span class="name">DirectoryLock</span><span class="signature pdoc-code condensed">(<span class="param"><span class="o">*</span><span class="n">args</span>, </span><span class="param"><span class="o">**</span><span class="n">kwargs</span></span>)</span>

                <label class="view-source-button" for="DirectoryLock.__init__-view-source"><span>View Source</span></label>

    </div>
    <a class="headerlink" href="#DirectoryLock.__init__"></a>
            <div class="pdoc-code codehilite"><pre><span></span><span id="DirectoryLock.__init__-1968"><a href="#DirectoryLock.__init__-1968"><span class="linenos">1968</span></a><span class="k">def</span><span class="w"> </span><span class="nf">_no_init_or_replace_init</span><span class="p">(</span><span class="bp">self</span><span class="p">,</span> <span class="o">*</span><span class="n">args</span><span class="p">,</span> <span class="o">**</span><span class="n">kwargs</span><span class="p">):</span>
</span><span id="DirectoryLock.__init__-1969"><a href="#DirectoryLock.__init__-1969"><span class="linenos">1969</span></a>    <span class="bp">cls</span> <span class="o">=</span> <span class="nb">type</span><span class="p">(</span><span class="bp">self</span><span class="p">)</span>
</span><span id="DirectoryLock.__init__-1970"><a href="#DirectoryLock.__init__-1970"><span class="linenos">1970</span></a>
</span><span id="DirectoryLock.__init__-1971"><a href="#DirectoryLock.__init__-1971"><span class="linenos">1971</span></a>    <span class="k">if</span> <span class="bp">cls</span><span class="o">.</span><span class="n">_is_protocol</span><span class="p">:</span>
</span><span id="DirectoryLock.__init__-1972"><a href="#DirectoryLock.__init__-1972"><span class="linenos">1972</span></a>        <span class="k">raise</span> <span class="ne">TypeError</span><span class="p">(</span><span class="s1">'Protocols cannot be instantiated'</span><span class="p">)</span>
</span><span id="DirectoryLock.__init__-1973"><a href="#DirectoryLock.__init__-1973"><span class="linenos">1973</span></a>
</span><span id="DirectoryLock.__init__-1974"><a href="#DirectoryLock.__init__-1974"><span class="linenos">1974</span></a>    <span class="c1"># Already using a custom `__init__`. No need to calculate correct</span>
</span><span id="DirectoryLock.__init__-1975"><a href="#DirectoryLock.__init__-1975"><span class="linenos">1975</span></a>    <span class="c1"># `__init__` to call. This can lead to RecursionError. See bpo-45121.</span>
</span><span id="DirectoryLock.__init__-1976"><a href="#DirectoryLock.__init__-1976"><span class="linenos">1976</span></a>    <span class="k">if</span> <span class="bp">cls</span><span class="o">.</span><span class="fm">__init__</span> <span class="ow">is</span> <span class="ow">not</span> <span class="n">_no_init_or_replace_init</span><span class="p">:</span>
</span><span id="DirectoryLock.__init__-1977"><a href="#DirectoryLock.__init__-1977"><span class="linenos">1977</span></a>        <span class="k">return</span>
</span><span id="DirectoryLock.__init__-1978"><a href="#DirectoryLock.__init__-1978"><span class="linenos">1978</span></a>
</span><span id="DirectoryLock.__init__-1979"><a href="#DirectoryLock.__init__-1979"><span class="linenos">1979</span></a>    <span class="c1"># Initially, `__init__` of a protocol subclass is set to `_no_init_or_replace_init`.</span>
</span><span id="DirectoryLock.__init__-1980"><a href="#DirectoryLock.__init__-1980"><span class="linenos">1980</span></a>    <span class="c1"># The first instantiation of the subclass will call `_no_init_or_replace_init` which</span>
</span><span id="DirectoryLock.__init__-1981"><a href="#DirectoryLock.__init__-1981"><span class="linenos">1981</span></a>    <span class="c1"># searches for a proper new `__init__` in the MRO. The new `__init__`</span>
</span><span id="DirectoryLock.__init__-1982"><a href="#DirectoryLock.__init__-1982"><span class="linenos">1982</span></a>    <span class="c1"># replaces the subclass' old `__init__` (ie `_no_init_or_replace_init`). Subsequent</span>
</span><span id="DirectoryLock.__init__-1983"><a href="#DirectoryLock.__init__-1983"><span class="linenos">1983</span></a>    <span class="c1"># instantiation of the protocol subclass will thus use the new</span>
</span><span id="DirectoryLock.__init__-1984"><a href="#DirectoryLock.__init__-1984"><span class="linenos">1984</span></a>    <span class="c1"># `__init__` and no longer call `_no_init_or_replace_init`.</span>
</span><span id="DirectoryLock.__init__-1985"><a href="#DirectoryLock.__init__-1985"><span class="linenos">1985</span></a>    <span class="k">for</span> <span class="n">base</span> <span class="ow">in</span> <span class="bp">cls</span><span class="o">.</span><span class="vm">__mro__</span><span class="p">:</span>
</span><span id="DirectoryLock.__init__-1986"><a href="#DirectoryLock.__init__-1986"><span class="linenos">1986</span></a>        <span class="n">init</span> <span class="o">=</span> <span class="n">base</span><span class="o">.</span><span class="vm">__dict__</span><span class="o">.</span><span class="n">get</span><span class="p">(</span><span class="s1">'__init__'</span><span class="p">,</span> <span class="n">_no_init_or_replace_init</span><span class="p">)</span>
</span><span id="DirectoryLock.__init__-1987"><a href="#DirectoryLock.__init__-1987"><span class="linenos">1987</span></a>        <span class="k">if</span> <span class="n">init</span> <span class="ow">is</span> <span class="ow">not</span> <span class="n">_no_init_or_replace_init</span><span class="p">:</span>
</span><span id="DirectoryLock.__init__-1988"><a href="#DirectoryLock.__init__-1988"><span class="linenos">1988</span></a>            <span class="bp">cls</span><span class="o">.</span><span class="fm">__init__</span> <span class="o">=</span> <span class="n">init</span>
</span><span id="DirectoryLock.__init__-1989"><a href="#DirectoryLock.__init__-1989"><span class="linenos">1989</span></a>            <span class="k">break</span>
</span><span id="DirectoryLock.__init__-1990"><a href="#DirectoryLock.__init__-1990"><span class="linenos">1990</span></a>    <span class="k">else</span><span class="p">:</span>
</span><span id="DirectoryLock.__init__-1991"><a href="#DirectoryLock.__init__-1991"><span class="linenos">1991</span></a>        <span class="c1"># should not happen</span>
</span><span id="DirectoryLock.__init__-1992"><a href="#DirectoryLock.__init__-1992"><span class="linenos">1992</span></a>        <span class="bp">cls</span><span class="o">.</span><span class="fm">__init__</span> <span class="o">=</span> <span class="nb">object</span><span class="o">.</span><span class="fm">__init__</span>
</span><span id="DirectoryLock.__init__-1993"><a href="#DirectoryLock.__init__-1993"><span class="linenos">1993</span></a>
</span><span id="DirectoryLock.__init__-1994"><a href="#DirectoryLock.__init__-1994"><span class="linenos">1994</span></a>    <span class="bp">cls</span><span class="o">.</span><span class="fm">__init__</span><span class="p">(</span><span class="bp">self</span><span class="p">,</span> <span class="o">*</span><span class="n">args</span><span class="p">,</span> <span class="o">**</span><span class="n">kwargs</span><span class="p">)</span>
</span></pre></div>


    

                            </div>
                            <div id="DirectoryLock.release" class="classattr">
                                        <input id="DirectoryLock.release-view-source" class="view-source-toggle-state" type="checkbox" aria-hidden="true" tabindex="-1">
<div class="attr function">
            
        <span class="def">def</span>
        <span class="name">release</span><span class="signature pdoc-code condensed">(<span class="param"><span class="bp">self</span></span><span class="return-annotation">) -> <span class="kc">None</span>:</span></span>

                <label class="view-source-button" for="DirectoryLock.release-view-source"><span>View Source</span></label>

    </div>
    <a class="headerlink" href="#DirectoryLock.release"></a>
            <div class="pdoc-code codehilite"><pre><span></span><span id="DirectoryLock.release-126"><a href="#DirectoryLock.release-126"><span class="linenos">126</span></a>    <span class="k">def</span><span class="w"> </span><span class="nf">release</span><span class="p">(</span><span class="bp">self</span><span class="p">)</span> <span class="o">-&gt;</span> <span class="kc">None</span><span class="p">:</span>
</span><span id="DirectoryLock.release-127"><a href="#DirectoryLock.release-127"><span class="linenos">127</span></a><span class="w">        </span><span class="sd">"""Release the lock. Called once, when tantivy no longer needs it.</span>
</span><span id="DirectoryLock.release-128"><a href="#DirectoryLock.release-128"><span class="linenos">128</span></a>
</span><span id="DirectoryLock.release-129"><a href="#DirectoryLock.release-129"><span class="linenos">129</span></a><span class="sd">        There is no caller to raise to: an exception is reported through</span>
</span><span id="DirectoryLock.release-130"><a href="#DirectoryLock.release-130"><span class="linenos">130</span></a><span class="sd">        ``sys.unraisablehook``, as for an error in ``__del__``, and the lock</span>
</span><span id="DirectoryLock.release-131"><a href="#DirectoryLock.release-131"><span class="linenos">131</span></a><span class="sd">        is not asked again.</span>
</span><span id="DirectoryLock.release-132"><a href="#DirectoryLock.release-132"><span class="linenos">132</span></a><span class="sd">        """</span>
</span></pre></div>


            <div class="docstring"><p>Release the lock. Called once, when tantivy no longer needs it.</p>

<p>There is no caller to raise to: an exception is reported through
<code>sys.unraisablehook</code>, as for an error in <code>__del__</code>, and the lock
is not asked again.</p>
</div>


                            </div>
                </section>
</main>

## FileReader

<main class="pdoc">
<section id="FileReader">
                            <input id="FileReader-view-source" class="view-source-toggle-state" type="checkbox" aria-hidden="true" tabindex="-1">
<div class="attr class">
                    <div class="decorator decorator-runtime_checkable">@runtime_checkable</div>

    <span class="def">class</span>
    <span class="name">FileReader</span><wbr>(<span class="base">typing.Protocol</span>):

                <label class="view-source-button" for="FileReader-view-source"><span>View Source</span></label>

    </div>
    <a class="headerlink" href="#FileReader"></a>
            <div class="pdoc-code codehilite"><pre><span></span><span id="FileReader-62"><a href="#FileReader-62"><span class="linenos">62</span></a><span class="nd">@runtime_checkable</span>
</span><span id="FileReader-63"><a href="#FileReader-63"><span class="linenos">63</span></a><span class="k">class</span><span class="w"> </span><span class="nc">FileReader</span><span class="p">(</span><span class="n">Protocol</span><span class="p">):</span>
</span><span id="FileReader-64"><a href="#FileReader-64"><span class="linenos">64</span></a><span class="w">    </span><span class="sd">"""An open file, returned by ``Directory.open_read``.</span>
</span><span id="FileReader-65"><a href="#FileReader-65"><span class="linenos">65</span></a>
</span><span id="FileReader-66"><a href="#FileReader-66"><span class="linenos">66</span></a><span class="sd">    tantivy keeps the reader for as long as it uses the file, which can be</span>
</span><span id="FileReader-67"><a href="#FileReader-67"><span class="linenos">67</span></a><span class="sd">    after the file is deleted or its name reused: a searcher opened before a</span>
</span><span id="FileReader-68"><a href="#FileReader-68"><span class="linenos">68</span></a><span class="sd">    merge keeps reading the segments it started with. So a reader must keep</span>
</span><span id="FileReader-69"><a href="#FileReader-69"><span class="linenos">69</span></a><span class="sd">    returning the same bytes for its whole life, whatever happens to the</span>
</span><span id="FileReader-70"><a href="#FileReader-70"><span class="linenos">70</span></a><span class="sd">    path. An in-memory directory can hold a reference to the immutable</span>
</span><span id="FileReader-71"><a href="#FileReader-71"><span class="linenos">71</span></a><span class="sd">    bytes; other backends can keep a file descriptor open or pin an object</span>
</span><span id="FileReader-72"><a href="#FileReader-72"><span class="linenos">72</span></a><span class="sd">    version.</span>
</span><span id="FileReader-73"><a href="#FileReader-73"><span class="linenos">73</span></a><span class="sd">    """</span>
</span><span id="FileReader-74"><a href="#FileReader-74"><span class="linenos">74</span></a>
</span><span id="FileReader-75"><a href="#FileReader-75"><span class="linenos">75</span></a>    <span class="k">def</span><span class="w"> </span><span class="nf">size</span><span class="p">(</span><span class="bp">self</span><span class="p">)</span> <span class="o">-&gt;</span> <span class="nb">int</span><span class="p">:</span>
</span><span id="FileReader-76"><a href="#FileReader-76"><span class="linenos">76</span></a><span class="w">        </span><span class="sd">"""Size of the file in bytes."""</span>
</span><span id="FileReader-77"><a href="#FileReader-77"><span class="linenos">77</span></a>
</span><span id="FileReader-78"><a href="#FileReader-78"><span class="linenos">78</span></a>    <span class="k">def</span><span class="w"> </span><span class="nf">read_range</span><span class="p">(</span><span class="bp">self</span><span class="p">,</span> <span class="n">start</span><span class="p">:</span> <span class="nb">int</span><span class="p">,</span> <span class="n">end</span><span class="p">:</span> <span class="nb">int</span><span class="p">)</span> <span class="o">-&gt;</span> <span class="nb">bytes</span><span class="p">:</span>
</span><span id="FileReader-79"><a href="#FileReader-79"><span class="linenos">79</span></a><span class="w">        </span><span class="sd">"""Bytes ``start`` to ``end`` (exclusive) of the file.</span>
</span><span id="FileReader-80"><a href="#FileReader-80"><span class="linenos">80</span></a>
</span><span id="FileReader-81"><a href="#FileReader-81"><span class="linenos">81</span></a><span class="sd">        Must return exactly ``end - start`` bytes. Searches make many small</span>
</span><span id="FileReader-82"><a href="#FileReader-82"><span class="linenos">82</span></a><span class="sd">        reads, so a directory over slow storage will usually want to cache</span>
</span><span id="FileReader-83"><a href="#FileReader-83"><span class="linenos">83</span></a><span class="sd">        them; index files never change once written, which makes caching</span>
</span><span id="FileReader-84"><a href="#FileReader-84"><span class="linenos">84</span></a><span class="sd">        safe. tantivy-py does no caching of its own.</span>
</span><span id="FileReader-85"><a href="#FileReader-85"><span class="linenos">85</span></a><span class="sd">        """</span>
</span></pre></div>


            <div class="docstring"><p>An open file, returned by <code><a href="#Directory.open_read">Directory.open_read</a></code>.</p>

<p>tantivy keeps the reader for as long as it uses the file, which can be
after the file is deleted or its name reused: a searcher opened before a
merge keeps reading the segments it started with. So a reader must keep
returning the same bytes for its whole life, whatever happens to the
path. An in-memory directory can hold a reference to the immutable
bytes; other backends can keep a file descriptor open or pin an object
version.</p>
</div>


                            <div id="FileReader.__init__" class="classattr">
                                        <input id="FileReader.__init__-view-source" class="view-source-toggle-state" type="checkbox" aria-hidden="true" tabindex="-1">
<div class="attr function">
            
        <span class="name">FileReader</span><span class="signature pdoc-code condensed">(<span class="param"><span class="o">*</span><span class="n">args</span>, </span><span class="param"><span class="o">**</span><span class="n">kwargs</span></span>)</span>

                <label class="view-source-button" for="FileReader.__init__-view-source"><span>View Source</span></label>

    </div>
    <a class="headerlink" href="#FileReader.__init__"></a>
            <div class="pdoc-code codehilite"><pre><span></span><span id="FileReader.__init__-1968"><a href="#FileReader.__init__-1968"><span class="linenos">1968</span></a><span class="k">def</span><span class="w"> </span><span class="nf">_no_init_or_replace_init</span><span class="p">(</span><span class="bp">self</span><span class="p">,</span> <span class="o">*</span><span class="n">args</span><span class="p">,</span> <span class="o">**</span><span class="n">kwargs</span><span class="p">):</span>
</span><span id="FileReader.__init__-1969"><a href="#FileReader.__init__-1969"><span class="linenos">1969</span></a>    <span class="bp">cls</span> <span class="o">=</span> <span class="nb">type</span><span class="p">(</span><span class="bp">self</span><span class="p">)</span>
</span><span id="FileReader.__init__-1970"><a href="#FileReader.__init__-1970"><span class="linenos">1970</span></a>
</span><span id="FileReader.__init__-1971"><a href="#FileReader.__init__-1971"><span class="linenos">1971</span></a>    <span class="k">if</span> <span class="bp">cls</span><span class="o">.</span><span class="n">_is_protocol</span><span class="p">:</span>
</span><span id="FileReader.__init__-1972"><a href="#FileReader.__init__-1972"><span class="linenos">1972</span></a>        <span class="k">raise</span> <span class="ne">TypeError</span><span class="p">(</span><span class="s1">'Protocols cannot be instantiated'</span><span class="p">)</span>
</span><span id="FileReader.__init__-1973"><a href="#FileReader.__init__-1973"><span class="linenos">1973</span></a>
</span><span id="FileReader.__init__-1974"><a href="#FileReader.__init__-1974"><span class="linenos">1974</span></a>    <span class="c1"># Already using a custom `__init__`. No need to calculate correct</span>
</span><span id="FileReader.__init__-1975"><a href="#FileReader.__init__-1975"><span class="linenos">1975</span></a>    <span class="c1"># `__init__` to call. This can lead to RecursionError. See bpo-45121.</span>
</span><span id="FileReader.__init__-1976"><a href="#FileReader.__init__-1976"><span class="linenos">1976</span></a>    <span class="k">if</span> <span class="bp">cls</span><span class="o">.</span><span class="fm">__init__</span> <span class="ow">is</span> <span class="ow">not</span> <span class="n">_no_init_or_replace_init</span><span class="p">:</span>
</span><span id="FileReader.__init__-1977"><a href="#FileReader.__init__-1977"><span class="linenos">1977</span></a>        <span class="k">return</span>
</span><span id="FileReader.__init__-1978"><a href="#FileReader.__init__-1978"><span class="linenos">1978</span></a>
</span><span id="FileReader.__init__-1979"><a href="#FileReader.__init__-1979"><span class="linenos">1979</span></a>    <span class="c1"># Initially, `__init__` of a protocol subclass is set to `_no_init_or_replace_init`.</span>
</span><span id="FileReader.__init__-1980"><a href="#FileReader.__init__-1980"><span class="linenos">1980</span></a>    <span class="c1"># The first instantiation of the subclass will call `_no_init_or_replace_init` which</span>
</span><span id="FileReader.__init__-1981"><a href="#FileReader.__init__-1981"><span class="linenos">1981</span></a>    <span class="c1"># searches for a proper new `__init__` in the MRO. The new `__init__`</span>
</span><span id="FileReader.__init__-1982"><a href="#FileReader.__init__-1982"><span class="linenos">1982</span></a>    <span class="c1"># replaces the subclass' old `__init__` (ie `_no_init_or_replace_init`). Subsequent</span>
</span><span id="FileReader.__init__-1983"><a href="#FileReader.__init__-1983"><span class="linenos">1983</span></a>    <span class="c1"># instantiation of the protocol subclass will thus use the new</span>
</span><span id="FileReader.__init__-1984"><a href="#FileReader.__init__-1984"><span class="linenos">1984</span></a>    <span class="c1"># `__init__` and no longer call `_no_init_or_replace_init`.</span>
</span><span id="FileReader.__init__-1985"><a href="#FileReader.__init__-1985"><span class="linenos">1985</span></a>    <span class="k">for</span> <span class="n">base</span> <span class="ow">in</span> <span class="bp">cls</span><span class="o">.</span><span class="vm">__mro__</span><span class="p">:</span>
</span><span id="FileReader.__init__-1986"><a href="#FileReader.__init__-1986"><span class="linenos">1986</span></a>        <span class="n">init</span> <span class="o">=</span> <span class="n">base</span><span class="o">.</span><span class="vm">__dict__</span><span class="o">.</span><span class="n">get</span><span class="p">(</span><span class="s1">'__init__'</span><span class="p">,</span> <span class="n">_no_init_or_replace_init</span><span class="p">)</span>
</span><span id="FileReader.__init__-1987"><a href="#FileReader.__init__-1987"><span class="linenos">1987</span></a>        <span class="k">if</span> <span class="n">init</span> <span class="ow">is</span> <span class="ow">not</span> <span class="n">_no_init_or_replace_init</span><span class="p">:</span>
</span><span id="FileReader.__init__-1988"><a href="#FileReader.__init__-1988"><span class="linenos">1988</span></a>            <span class="bp">cls</span><span class="o">.</span><span class="fm">__init__</span> <span class="o">=</span> <span class="n">init</span>
</span><span id="FileReader.__init__-1989"><a href="#FileReader.__init__-1989"><span class="linenos">1989</span></a>            <span class="k">break</span>
</span><span id="FileReader.__init__-1990"><a href="#FileReader.__init__-1990"><span class="linenos">1990</span></a>    <span class="k">else</span><span class="p">:</span>
</span><span id="FileReader.__init__-1991"><a href="#FileReader.__init__-1991"><span class="linenos">1991</span></a>        <span class="c1"># should not happen</span>
</span><span id="FileReader.__init__-1992"><a href="#FileReader.__init__-1992"><span class="linenos">1992</span></a>        <span class="bp">cls</span><span class="o">.</span><span class="fm">__init__</span> <span class="o">=</span> <span class="nb">object</span><span class="o">.</span><span class="fm">__init__</span>
</span><span id="FileReader.__init__-1993"><a href="#FileReader.__init__-1993"><span class="linenos">1993</span></a>
</span><span id="FileReader.__init__-1994"><a href="#FileReader.__init__-1994"><span class="linenos">1994</span></a>    <span class="bp">cls</span><span class="o">.</span><span class="fm">__init__</span><span class="p">(</span><span class="bp">self</span><span class="p">,</span> <span class="o">*</span><span class="n">args</span><span class="p">,</span> <span class="o">**</span><span class="n">kwargs</span><span class="p">)</span>
</span></pre></div>


    

                            </div>
                            <div id="FileReader.read_range" class="classattr">
                                        <input id="FileReader.read_range-view-source" class="view-source-toggle-state" type="checkbox" aria-hidden="true" tabindex="-1">
<div class="attr function">
            
        <span class="def">def</span>
        <span class="name">read_range</span><span class="signature pdoc-code condensed">(<span class="param"><span class="bp">self</span>, </span><span class="param"><span class="n">start</span><span class="p">:</span> <span class="nb">int</span>, </span><span class="param"><span class="n">end</span><span class="p">:</span> <span class="nb">int</span></span><span class="return-annotation">) -> <span class="nb">bytes</span>:</span></span>

                <label class="view-source-button" for="FileReader.read_range-view-source"><span>View Source</span></label>

    </div>
    <a class="headerlink" href="#FileReader.read_range"></a>
            <div class="pdoc-code codehilite"><pre><span></span><span id="FileReader.read_range-78"><a href="#FileReader.read_range-78"><span class="linenos">78</span></a>    <span class="k">def</span><span class="w"> </span><span class="nf">read_range</span><span class="p">(</span><span class="bp">self</span><span class="p">,</span> <span class="n">start</span><span class="p">:</span> <span class="nb">int</span><span class="p">,</span> <span class="n">end</span><span class="p">:</span> <span class="nb">int</span><span class="p">)</span> <span class="o">-&gt;</span> <span class="nb">bytes</span><span class="p">:</span>
</span><span id="FileReader.read_range-79"><a href="#FileReader.read_range-79"><span class="linenos">79</span></a><span class="w">        </span><span class="sd">"""Bytes ``start`` to ``end`` (exclusive) of the file.</span>
</span><span id="FileReader.read_range-80"><a href="#FileReader.read_range-80"><span class="linenos">80</span></a>
</span><span id="FileReader.read_range-81"><a href="#FileReader.read_range-81"><span class="linenos">81</span></a><span class="sd">        Must return exactly ``end - start`` bytes. Searches make many small</span>
</span><span id="FileReader.read_range-82"><a href="#FileReader.read_range-82"><span class="linenos">82</span></a><span class="sd">        reads, so a directory over slow storage will usually want to cache</span>
</span><span id="FileReader.read_range-83"><a href="#FileReader.read_range-83"><span class="linenos">83</span></a><span class="sd">        them; index files never change once written, which makes caching</span>
</span><span id="FileReader.read_range-84"><a href="#FileReader.read_range-84"><span class="linenos">84</span></a><span class="sd">        safe. tantivy-py does no caching of its own.</span>
</span><span id="FileReader.read_range-85"><a href="#FileReader.read_range-85"><span class="linenos">85</span></a><span class="sd">        """</span>
</span></pre></div>


            <div class="docstring"><p>Bytes <code>start</code> to <code>end</code> (exclusive) of the file.</p>

<p>Must return exactly <code>end - start</code> bytes. Searches make many small
reads, so a directory over slow storage will usually want to cache
them; index files never change once written, which makes caching
safe. tantivy-py does no caching of its own.</p>
</div>


                            </div>
                            <div id="FileReader.size" class="classattr">
                                        <input id="FileReader.size-view-source" class="view-source-toggle-state" type="checkbox" aria-hidden="true" tabindex="-1">
<div class="attr function">
            
        <span class="def">def</span>
        <span class="name">size</span><span class="signature pdoc-code condensed">(<span class="param"><span class="bp">self</span></span><span class="return-annotation">) -> <span class="nb">int</span>:</span></span>

                <label class="view-source-button" for="FileReader.size-view-source"><span>View Source</span></label>

    </div>
    <a class="headerlink" href="#FileReader.size"></a>
            <div class="pdoc-code codehilite"><pre><span></span><span id="FileReader.size-75"><a href="#FileReader.size-75"><span class="linenos">75</span></a>    <span class="k">def</span><span class="w"> </span><span class="nf">size</span><span class="p">(</span><span class="bp">self</span><span class="p">)</span> <span class="o">-&gt;</span> <span class="nb">int</span><span class="p">:</span>
</span><span id="FileReader.size-76"><a href="#FileReader.size-76"><span class="linenos">76</span></a><span class="w">        </span><span class="sd">"""Size of the file in bytes."""</span>
</span></pre></div>


            <div class="docstring"><p>Size of the file in bytes.</p>
</div>


                            </div>
                </section>
</main>

## FileWriter

<main class="pdoc">
<section id="FileWriter">
                            <input id="FileWriter-view-source" class="view-source-toggle-state" type="checkbox" aria-hidden="true" tabindex="-1">
<div class="attr class">
                    <div class="decorator decorator-runtime_checkable">@runtime_checkable</div>

    <span class="def">class</span>
    <span class="name">FileWriter</span><wbr>(<span class="base">typing.Protocol</span>):

                <label class="view-source-button" for="FileWriter-view-source"><span>View Source</span></label>

    </div>
    <a class="headerlink" href="#FileWriter"></a>
            <div class="pdoc-code codehilite"><pre><span></span><span id="FileWriter-88"><a href="#FileWriter-88"><span class="linenos"> 88</span></a><span class="nd">@runtime_checkable</span>
</span><span id="FileWriter-89"><a href="#FileWriter-89"><span class="linenos"> 89</span></a><span class="k">class</span><span class="w"> </span><span class="nc">FileWriter</span><span class="p">(</span><span class="n">Protocol</span><span class="p">):</span>
</span><span id="FileWriter-90"><a href="#FileWriter-90"><span class="linenos"> 90</span></a><span class="w">    </span><span class="sd">"""A file being written, returned by ``Directory.open_write``.</span>
</span><span id="FileWriter-91"><a href="#FileWriter-91"><span class="linenos"> 91</span></a>
</span><span id="FileWriter-92"><a href="#FileWriter-92"><span class="linenos"> 92</span></a><span class="sd">    The file must not become visible (to ``exists`` or ``open_read``) until</span>
</span><span id="FileWriter-93"><a href="#FileWriter-93"><span class="linenos"> 93</span></a><span class="sd">    ``close`` returns. Index files are written once and never modified</span>
</span><span id="FileWriter-94"><a href="#FileWriter-94"><span class="linenos"> 94</span></a><span class="sd">    afterwards.</span>
</span><span id="FileWriter-95"><a href="#FileWriter-95"><span class="linenos"> 95</span></a>
</span><span id="FileWriter-96"><a href="#FileWriter-96"><span class="linenos"> 96</span></a><span class="sd">    A writer may also have an ``abort()`` method, taking no arguments. If it</span>
</span><span id="FileWriter-97"><a href="#FileWriter-97"><span class="linenos"> 97</span></a><span class="sd">    does, tantivy calls it instead of ``close`` when it abandons the file,</span>
</span><span id="FileWriter-98"><a href="#FileWriter-98"><span class="linenos"> 98</span></a><span class="sd">    for example after an error or a failed ``write``, so the backend can</span>
</span><span id="FileWriter-99"><a href="#FileWriter-99"><span class="linenos"> 99</span></a><span class="sd">    discard the partial data. Without one, an abandoned file is simply never</span>
</span><span id="FileWriter-100"><a href="#FileWriter-100"><span class="linenos">100</span></a><span class="sd">    closed. It is not declared here, so that writers without it still match</span>
</span><span id="FileWriter-101"><a href="#FileWriter-101"><span class="linenos">101</span></a><span class="sd">    this protocol.</span>
</span><span id="FileWriter-102"><a href="#FileWriter-102"><span class="linenos">102</span></a><span class="sd">    """</span>
</span><span id="FileWriter-103"><a href="#FileWriter-103"><span class="linenos">103</span></a>
</span><span id="FileWriter-104"><a href="#FileWriter-104"><span class="linenos">104</span></a>    <span class="k">def</span><span class="w"> </span><span class="nf">write</span><span class="p">(</span><span class="bp">self</span><span class="p">,</span> <span class="n">data</span><span class="p">:</span> <span class="nb">bytes</span><span class="p">)</span> <span class="o">-&gt;</span> <span class="n">Optional</span><span class="p">[</span><span class="nb">int</span><span class="p">]:</span>
</span><span id="FileWriter-105"><a href="#FileWriter-105"><span class="linenos">105</span></a><span class="w">        </span><span class="sd">"""Append all of ``data``, a chunk of at most 1 MiB.</span>
</span><span id="FileWriter-106"><a href="#FileWriter-106"><span class="linenos">106</span></a>
</span><span id="FileWriter-107"><a href="#FileWriter-107"><span class="linenos">107</span></a><span class="sd">        Return None, or ``len(data)`` as a Python file object would. Anything</span>
</span><span id="FileWriter-108"><a href="#FileWriter-108"><span class="linenos">108</span></a><span class="sd">        else, including a shorter count, fails the write, and with it the</span>
</span><span id="FileWriter-109"><a href="#FileWriter-109"><span class="linenos">109</span></a><span class="sd">        commit; so does raising. A file with a failed write is never closed.</span>
</span><span id="FileWriter-110"><a href="#FileWriter-110"><span class="linenos">110</span></a><span class="sd">        """</span>
</span><span id="FileWriter-111"><a href="#FileWriter-111"><span class="linenos">111</span></a>
</span><span id="FileWriter-112"><a href="#FileWriter-112"><span class="linenos">112</span></a>    <span class="k">def</span><span class="w"> </span><span class="nf">close</span><span class="p">(</span><span class="bp">self</span><span class="p">)</span> <span class="o">-&gt;</span> <span class="kc">None</span><span class="p">:</span>
</span><span id="FileWriter-113"><a href="#FileWriter-113"><span class="linenos">113</span></a><span class="w">        </span><span class="sd">"""Finish the file and make it visible. Called at most once.</span>
</span><span id="FileWriter-114"><a href="#FileWriter-114"><span class="linenos">114</span></a>
</span><span id="FileWriter-115"><a href="#FileWriter-115"><span class="linenos">115</span></a><span class="sd">        If ``close`` raises, the commit fails with that error and tantivy</span>
</span><span id="FileWriter-116"><a href="#FileWriter-116"><span class="linenos">116</span></a><span class="sd">        does not call ``abort``: whatever ``close`` had started (finalising a</span>
</span><span id="FileWriter-117"><a href="#FileWriter-117"><span class="linenos">117</span></a><span class="sd">        multipart upload, say) is the backend's to clean up before raising.</span>
</span><span id="FileWriter-118"><a href="#FileWriter-118"><span class="linenos">118</span></a><span class="sd">        The file must not be left visible unless it is complete.</span>
</span><span id="FileWriter-119"><a href="#FileWriter-119"><span class="linenos">119</span></a><span class="sd">        """</span>
</span></pre></div>


            <div class="docstring"><p>A file being written, returned by <code><a href="#Directory.open_write">Directory.open_write</a></code>.</p>

<p>The file must not become visible (to <code>exists</code> or <code>open_read</code>) until
<code><a href="#FileWriter.close">close</a></code> returns. Index files are written once and never modified
afterwards.</p>

<p>A writer may also have an <code>abort()</code> method, taking no arguments. If it
does, tantivy calls it instead of <code><a href="#FileWriter.close">close</a></code> when it abandons the file,
for example after an error or a failed <code><a href="#FileWriter.write">write</a></code>, so the backend can
discard the partial data. Without one, an abandoned file is simply never
closed. It is not declared here, so that writers without it still match
this protocol.</p>
</div>


                            <div id="FileWriter.__init__" class="classattr">
                                        <input id="FileWriter.__init__-view-source" class="view-source-toggle-state" type="checkbox" aria-hidden="true" tabindex="-1">
<div class="attr function">
            
        <span class="name">FileWriter</span><span class="signature pdoc-code condensed">(<span class="param"><span class="o">*</span><span class="n">args</span>, </span><span class="param"><span class="o">**</span><span class="n">kwargs</span></span>)</span>

                <label class="view-source-button" for="FileWriter.__init__-view-source"><span>View Source</span></label>

    </div>
    <a class="headerlink" href="#FileWriter.__init__"></a>
            <div class="pdoc-code codehilite"><pre><span></span><span id="FileWriter.__init__-1968"><a href="#FileWriter.__init__-1968"><span class="linenos">1968</span></a><span class="k">def</span><span class="w"> </span><span class="nf">_no_init_or_replace_init</span><span class="p">(</span><span class="bp">self</span><span class="p">,</span> <span class="o">*</span><span class="n">args</span><span class="p">,</span> <span class="o">**</span><span class="n">kwargs</span><span class="p">):</span>
</span><span id="FileWriter.__init__-1969"><a href="#FileWriter.__init__-1969"><span class="linenos">1969</span></a>    <span class="bp">cls</span> <span class="o">=</span> <span class="nb">type</span><span class="p">(</span><span class="bp">self</span><span class="p">)</span>
</span><span id="FileWriter.__init__-1970"><a href="#FileWriter.__init__-1970"><span class="linenos">1970</span></a>
</span><span id="FileWriter.__init__-1971"><a href="#FileWriter.__init__-1971"><span class="linenos">1971</span></a>    <span class="k">if</span> <span class="bp">cls</span><span class="o">.</span><span class="n">_is_protocol</span><span class="p">:</span>
</span><span id="FileWriter.__init__-1972"><a href="#FileWriter.__init__-1972"><span class="linenos">1972</span></a>        <span class="k">raise</span> <span class="ne">TypeError</span><span class="p">(</span><span class="s1">'Protocols cannot be instantiated'</span><span class="p">)</span>
</span><span id="FileWriter.__init__-1973"><a href="#FileWriter.__init__-1973"><span class="linenos">1973</span></a>
</span><span id="FileWriter.__init__-1974"><a href="#FileWriter.__init__-1974"><span class="linenos">1974</span></a>    <span class="c1"># Already using a custom `__init__`. No need to calculate correct</span>
</span><span id="FileWriter.__init__-1975"><a href="#FileWriter.__init__-1975"><span class="linenos">1975</span></a>    <span class="c1"># `__init__` to call. This can lead to RecursionError. See bpo-45121.</span>
</span><span id="FileWriter.__init__-1976"><a href="#FileWriter.__init__-1976"><span class="linenos">1976</span></a>    <span class="k">if</span> <span class="bp">cls</span><span class="o">.</span><span class="fm">__init__</span> <span class="ow">is</span> <span class="ow">not</span> <span class="n">_no_init_or_replace_init</span><span class="p">:</span>
</span><span id="FileWriter.__init__-1977"><a href="#FileWriter.__init__-1977"><span class="linenos">1977</span></a>        <span class="k">return</span>
</span><span id="FileWriter.__init__-1978"><a href="#FileWriter.__init__-1978"><span class="linenos">1978</span></a>
</span><span id="FileWriter.__init__-1979"><a href="#FileWriter.__init__-1979"><span class="linenos">1979</span></a>    <span class="c1"># Initially, `__init__` of a protocol subclass is set to `_no_init_or_replace_init`.</span>
</span><span id="FileWriter.__init__-1980"><a href="#FileWriter.__init__-1980"><span class="linenos">1980</span></a>    <span class="c1"># The first instantiation of the subclass will call `_no_init_or_replace_init` which</span>
</span><span id="FileWriter.__init__-1981"><a href="#FileWriter.__init__-1981"><span class="linenos">1981</span></a>    <span class="c1"># searches for a proper new `__init__` in the MRO. The new `__init__`</span>
</span><span id="FileWriter.__init__-1982"><a href="#FileWriter.__init__-1982"><span class="linenos">1982</span></a>    <span class="c1"># replaces the subclass' old `__init__` (ie `_no_init_or_replace_init`). Subsequent</span>
</span><span id="FileWriter.__init__-1983"><a href="#FileWriter.__init__-1983"><span class="linenos">1983</span></a>    <span class="c1"># instantiation of the protocol subclass will thus use the new</span>
</span><span id="FileWriter.__init__-1984"><a href="#FileWriter.__init__-1984"><span class="linenos">1984</span></a>    <span class="c1"># `__init__` and no longer call `_no_init_or_replace_init`.</span>
</span><span id="FileWriter.__init__-1985"><a href="#FileWriter.__init__-1985"><span class="linenos">1985</span></a>    <span class="k">for</span> <span class="n">base</span> <span class="ow">in</span> <span class="bp">cls</span><span class="o">.</span><span class="vm">__mro__</span><span class="p">:</span>
</span><span id="FileWriter.__init__-1986"><a href="#FileWriter.__init__-1986"><span class="linenos">1986</span></a>        <span class="n">init</span> <span class="o">=</span> <span class="n">base</span><span class="o">.</span><span class="vm">__dict__</span><span class="o">.</span><span class="n">get</span><span class="p">(</span><span class="s1">'__init__'</span><span class="p">,</span> <span class="n">_no_init_or_replace_init</span><span class="p">)</span>
</span><span id="FileWriter.__init__-1987"><a href="#FileWriter.__init__-1987"><span class="linenos">1987</span></a>        <span class="k">if</span> <span class="n">init</span> <span class="ow">is</span> <span class="ow">not</span> <span class="n">_no_init_or_replace_init</span><span class="p">:</span>
</span><span id="FileWriter.__init__-1988"><a href="#FileWriter.__init__-1988"><span class="linenos">1988</span></a>            <span class="bp">cls</span><span class="o">.</span><span class="fm">__init__</span> <span class="o">=</span> <span class="n">init</span>
</span><span id="FileWriter.__init__-1989"><a href="#FileWriter.__init__-1989"><span class="linenos">1989</span></a>            <span class="k">break</span>
</span><span id="FileWriter.__init__-1990"><a href="#FileWriter.__init__-1990"><span class="linenos">1990</span></a>    <span class="k">else</span><span class="p">:</span>
</span><span id="FileWriter.__init__-1991"><a href="#FileWriter.__init__-1991"><span class="linenos">1991</span></a>        <span class="c1"># should not happen</span>
</span><span id="FileWriter.__init__-1992"><a href="#FileWriter.__init__-1992"><span class="linenos">1992</span></a>        <span class="bp">cls</span><span class="o">.</span><span class="fm">__init__</span> <span class="o">=</span> <span class="nb">object</span><span class="o">.</span><span class="fm">__init__</span>
</span><span id="FileWriter.__init__-1993"><a href="#FileWriter.__init__-1993"><span class="linenos">1993</span></a>
</span><span id="FileWriter.__init__-1994"><a href="#FileWriter.__init__-1994"><span class="linenos">1994</span></a>    <span class="bp">cls</span><span class="o">.</span><span class="fm">__init__</span><span class="p">(</span><span class="bp">self</span><span class="p">,</span> <span class="o">*</span><span class="n">args</span><span class="p">,</span> <span class="o">**</span><span class="n">kwargs</span><span class="p">)</span>
</span></pre></div>


    

                            </div>
                            <div id="FileWriter.close" class="classattr">
                                        <input id="FileWriter.close-view-source" class="view-source-toggle-state" type="checkbox" aria-hidden="true" tabindex="-1">
<div class="attr function">
            
        <span class="def">def</span>
        <span class="name">close</span><span class="signature pdoc-code condensed">(<span class="param"><span class="bp">self</span></span><span class="return-annotation">) -> <span class="kc">None</span>:</span></span>

                <label class="view-source-button" for="FileWriter.close-view-source"><span>View Source</span></label>

    </div>
    <a class="headerlink" href="#FileWriter.close"></a>
            <div class="pdoc-code codehilite"><pre><span></span><span id="FileWriter.close-112"><a href="#FileWriter.close-112"><span class="linenos">112</span></a>    <span class="k">def</span><span class="w"> </span><span class="nf">close</span><span class="p">(</span><span class="bp">self</span><span class="p">)</span> <span class="o">-&gt;</span> <span class="kc">None</span><span class="p">:</span>
</span><span id="FileWriter.close-113"><a href="#FileWriter.close-113"><span class="linenos">113</span></a><span class="w">        </span><span class="sd">"""Finish the file and make it visible. Called at most once.</span>
</span><span id="FileWriter.close-114"><a href="#FileWriter.close-114"><span class="linenos">114</span></a>
</span><span id="FileWriter.close-115"><a href="#FileWriter.close-115"><span class="linenos">115</span></a><span class="sd">        If ``close`` raises, the commit fails with that error and tantivy</span>
</span><span id="FileWriter.close-116"><a href="#FileWriter.close-116"><span class="linenos">116</span></a><span class="sd">        does not call ``abort``: whatever ``close`` had started (finalising a</span>
</span><span id="FileWriter.close-117"><a href="#FileWriter.close-117"><span class="linenos">117</span></a><span class="sd">        multipart upload, say) is the backend's to clean up before raising.</span>
</span><span id="FileWriter.close-118"><a href="#FileWriter.close-118"><span class="linenos">118</span></a><span class="sd">        The file must not be left visible unless it is complete.</span>
</span><span id="FileWriter.close-119"><a href="#FileWriter.close-119"><span class="linenos">119</span></a><span class="sd">        """</span>
</span></pre></div>


            <div class="docstring"><p>Finish the file and make it visible. Called at most once.</p>

<p>If <code><a href="#FileWriter.close">close</a></code> raises, the commit fails with that error and tantivy
does not call <code>abort</code>: whatever <code><a href="#FileWriter.close">close</a></code> had started (finalising a
multipart upload, say) is the backend's to clean up before raising.
The file must not be left visible unless it is complete.</p>
</div>


                            </div>
                            <div id="FileWriter.write" class="classattr">
                                        <input id="FileWriter.write-view-source" class="view-source-toggle-state" type="checkbox" aria-hidden="true" tabindex="-1">
<div class="attr function">
            
        <span class="def">def</span>
        <span class="name">write</span><span class="signature pdoc-code condensed">(<span class="param"><span class="bp">self</span>, </span><span class="param"><span class="n">data</span><span class="p">:</span> <span class="nb">bytes</span></span><span class="return-annotation">) -> <span class="n">Optional</span><span class="p">[</span><span class="nb">int</span><span class="p">]</span>:</span></span>

                <label class="view-source-button" for="FileWriter.write-view-source"><span>View Source</span></label>

    </div>
    <a class="headerlink" href="#FileWriter.write"></a>
            <div class="pdoc-code codehilite"><pre><span></span><span id="FileWriter.write-104"><a href="#FileWriter.write-104"><span class="linenos">104</span></a>    <span class="k">def</span><span class="w"> </span><span class="nf">write</span><span class="p">(</span><span class="bp">self</span><span class="p">,</span> <span class="n">data</span><span class="p">:</span> <span class="nb">bytes</span><span class="p">)</span> <span class="o">-&gt;</span> <span class="n">Optional</span><span class="p">[</span><span class="nb">int</span><span class="p">]:</span>
</span><span id="FileWriter.write-105"><a href="#FileWriter.write-105"><span class="linenos">105</span></a><span class="w">        </span><span class="sd">"""Append all of ``data``, a chunk of at most 1 MiB.</span>
</span><span id="FileWriter.write-106"><a href="#FileWriter.write-106"><span class="linenos">106</span></a>
</span><span id="FileWriter.write-107"><a href="#FileWriter.write-107"><span class="linenos">107</span></a><span class="sd">        Return None, or ``len(data)`` as a Python file object would. Anything</span>
</span><span id="FileWriter.write-108"><a href="#FileWriter.write-108"><span class="linenos">108</span></a><span class="sd">        else, including a shorter count, fails the write, and with it the</span>
</span><span id="FileWriter.write-109"><a href="#FileWriter.write-109"><span class="linenos">109</span></a><span class="sd">        commit; so does raising. A file with a failed write is never closed.</span>
</span><span id="FileWriter.write-110"><a href="#FileWriter.write-110"><span class="linenos">110</span></a><span class="sd">        """</span>
</span></pre></div>


            <div class="docstring"><p>Append all of <code>data</code>, a chunk of at most 1 MiB.</p>

<p>Return None, or <code>len(data)</code> as a Python file object would. Anything
else, including a shorter count, fails the write, and with it the
commit; so does raising. A file with a failed write is never closed.</p>
</div>


                            </div>
                </section>
</main>

<style>pre{line-height:125%;}span.linenos{color:inherit; background-color:transparent; padding-left:5px; padding-right:20px;}.pdoc-code .hll{background-color:#ffffcc}.pdoc-code{background:#f8f8f8;}.pdoc-code .c{color:#3D7B7B; font-style:italic}.pdoc-code .err{border:1px solid #FF0000}.pdoc-code .k{color:#008000; font-weight:bold}.pdoc-code .o{color:#666666}.pdoc-code .ch{color:#3D7B7B; font-style:italic}.pdoc-code .cm{color:#3D7B7B; font-style:italic}.pdoc-code .cp{color:#9C6500}.pdoc-code .cpf{color:#3D7B7B; font-style:italic}.pdoc-code .c1{color:#3D7B7B; font-style:italic}.pdoc-code .cs{color:#3D7B7B; font-style:italic}.pdoc-code .gd{color:#A00000}.pdoc-code .ge{font-style:italic}.pdoc-code .gr{color:#E40000}.pdoc-code .gh{color:#000080; font-weight:bold}.pdoc-code .gi{color:#008400}.pdoc-code .go{color:#717171}.pdoc-code .gp{color:#000080; font-weight:bold}.pdoc-code .gs{font-weight:bold}.pdoc-code .gu{color:#800080; font-weight:bold}.pdoc-code .gt{color:#0044DD}.pdoc-code .kc{color:#008000; font-weight:bold}.pdoc-code .kd{color:#008000; font-weight:bold}.pdoc-code .kn{color:#008000; font-weight:bold}.pdoc-code .kp{color:#008000}.pdoc-code .kr{color:#008000; font-weight:bold}.pdoc-code .kt{color:#B00040}.pdoc-code .m{color:#666666}.pdoc-code .s{color:#BA2121}.pdoc-code .na{color:#687822}.pdoc-code .nb{color:#008000}.pdoc-code .nc{color:#0000FF; font-weight:bold}.pdoc-code .no{color:#880000}.pdoc-code .nd{color:#AA22FF}.pdoc-code .ni{color:#717171; font-weight:bold}.pdoc-code .ne{color:#CB3F38; font-weight:bold}.pdoc-code .nf{color:#0000FF}.pdoc-code .nl{color:#767600}.pdoc-code .nn{color:#0000FF; font-weight:bold}.pdoc-code .nt{color:#008000; font-weight:bold}.pdoc-code .nv{color:#19177C}.pdoc-code .ow{color:#AA22FF; font-weight:bold}.pdoc-code .w{color:#bbbbbb}.pdoc-code .mb{color:#666666}.pdoc-code .mf{color:#666666}.pdoc-code .mh{color:#666666}.pdoc-code .mi{color:#666666}.pdoc-code .mo{color:#666666}.pdoc-code .sa{color:#BA2121}.pdoc-code .sb{color:#BA2121}.pdoc-code .sc{color:#BA2121}.pdoc-code .dl{color:#BA2121}.pdoc-code .sd{color:#BA2121; font-style:italic}.pdoc-code .s2{color:#BA2121}.pdoc-code .se{color:#AA5D1F; font-weight:bold}.pdoc-code .sh{color:#BA2121}.pdoc-code .si{color:#A45A77; font-weight:bold}.pdoc-code .sx{color:#008000}.pdoc-code .sr{color:#A45A77}.pdoc-code .s1{color:#BA2121}.pdoc-code .ss{color:#19177C}.pdoc-code .bp{color:#008000}.pdoc-code .fm{color:#0000FF}.pdoc-code .vc{color:#19177C}.pdoc-code .vg{color:#19177C}.pdoc-code .vi{color:#19177C}.pdoc-code .vm{color:#19177C}.pdoc-code .il{color:#666666}</style><style>:root{--pdoc-background:#fff;}.pdoc{--text:#212529;--muted:#6c757d;--link:#3660a5;--link-hover:#1659c5;--code:#f8f8f8;--active:#fff598;--accent:#eee;--accent2:#c1c1c1;--nav-hover:rgba(255, 255, 255, 0.5);--name:#0066BB;--def:#008800;--annotation:#007020;}</style><style>.pdoc{color:var(--text);box-sizing:border-box;line-height:1.5;background:none;}.pdoc .pdoc-button{cursor:pointer;display:inline-block;border:solid black 1px;border-radius:2px;font-size:.75rem;padding:calc(0.5em - 1px) 1em;transition:100ms all;}.pdoc .alert{padding:1rem 1rem 1rem calc(1.5rem + 24px);border:1px solid transparent;border-radius:.25rem;background-repeat:no-repeat;background-position:.75rem center;margin-bottom:1rem;}.pdoc .alert > em{display:none;}.pdoc .alert > *:last-child{margin-bottom:0;}.pdoc .alert.note{color:#084298;background-color:#cfe2ff;border-color:#b6d4fe;background-image:url("data:image/svg+xml,%3Csvg%20xmlns%3D%22http%3A//www.w3.org/2000/svg%22%20width%3D%2224%22%20height%3D%2224%22%20fill%3D%22%23084298%22%20viewBox%3D%220%200%2016%2016%22%3E%3Cpath%20d%3D%22M8%2016A8%208%200%201%200%208%200a8%208%200%200%200%200%2016zm.93-9.412-1%204.705c-.07.34.029.533.304.533.194%200%20.487-.07.686-.246l-.088.416c-.287.346-.92.598-1.465.598-.703%200-1.002-.422-.808-1.319l.738-3.468c.064-.293.006-.399-.287-.47l-.451-.081.082-.381%202.29-.287zM8%205.5a1%201%200%201%201%200-2%201%201%200%200%201%200%202z%22/%3E%3C/svg%3E");}.pdoc .alert.tip{color:#0a3622;background-color:#d1e7dd;border-color:#a3cfbb;background-image:url("data:image/svg+xml,%3Csvg%20xmlns%3D%22http%3A//www.w3.org/2000/svg%22%20width%3D%2224%22%20height%3D%2224%22%20fill%3D%22%230a3622%22%20viewBox%3D%220%200%2016%2016%22%3E%3Cpath%20d%3D%22M2%206a6%206%200%201%201%2010.174%204.31c-.203.196-.359.4-.453.619l-.762%201.769A.5.5%200%200%201%2010.5%2013a.5.5%200%200%201%200%201%20.5.5%200%200%201%200%201l-.224.447a1%201%200%200%201-.894.553H6.618a1%201%200%200%201-.894-.553L5.5%2015a.5.5%200%200%201%200-1%20.5.5%200%200%201%200-1%20.5.5%200%200%201-.46-.302l-.761-1.77a2%202%200%200%200-.453-.618A5.98%205.98%200%200%201%202%206m6-5a5%205%200%200%200-3.479%208.592c.263.254.514.564.676.941L5.83%2012h4.342l.632-1.467c.162-.377.413-.687.676-.941A5%205%200%200%200%208%201%22/%3E%3C/svg%3E");}.pdoc .alert.important{color:#055160;background-color:#cff4fc;border-color:#9eeaf9;background-image:url("data:image/svg+xml,%3Csvg%20xmlns%3D%22http%3A//www.w3.org/2000/svg%22%20width%3D%2224%22%20height%3D%2224%22%20fill%3D%22%23055160%22%20viewBox%3D%220%200%2016%2016%22%3E%3Cpath%20d%3D%22M2%200a2%202%200%200%200-2%202v12a2%202%200%200%200%202%202h12a2%202%200%200%200%202-2V2a2%202%200%200%200-2-2zm6%204c.535%200%20.954.462.9.995l-.35%203.507a.552.552%200%200%201-1.1%200L7.1%204.995A.905.905%200%200%201%208%204m.002%206a1%201%200%201%201%200%202%201%201%200%200%201%200-2%22/%3E%3C/svg%3E");}.pdoc .alert.warning{color:#664d03;background-color:#fff3cd;border-color:#ffecb5;background-image:url("data:image/svg+xml,%3Csvg%20xmlns%3D%22http%3A//www.w3.org/2000/svg%22%20width%3D%2224%22%20height%3D%2224%22%20fill%3D%22%23664d03%22%20viewBox%3D%220%200%2016%2016%22%3E%3Cpath%20d%3D%22M8.982%201.566a1.13%201.13%200%200%200-1.96%200L.165%2013.233c-.457.778.091%201.767.98%201.767h13.713c.889%200%201.438-.99.98-1.767L8.982%201.566zM8%205c.535%200%20.954.462.9.995l-.35%203.507a.552.552%200%200%201-1.1%200L7.1%205.995A.905.905%200%200%201%208%205zm.002%206a1%201%200%201%201%200%202%201%201%200%200%201%200-2z%22/%3E%3C/svg%3E");}.pdoc .alert.caution{color:#842029;background-color:#f8d7da;border-color:#f5c2c7;background-image:url("data:image/svg+xml,%3Csvg%20xmlns%3D%22http%3A//www.w3.org/2000/svg%22%20width%3D%2224%22%20height%3D%2224%22%20fill%3D%22%23842029%22%20viewBox%3D%220%200%2016%2016%22%3E%3Cpath%20d%3D%22M11.46.146A.5.5%200%200%200%2011.107%200H4.893a.5.5%200%200%200-.353.146L.146%204.54A.5.5%200%200%200%200%204.893v6.214a.5.5%200%200%200%20.146.353l4.394%204.394a.5.5%200%200%200%20.353.146h6.214a.5.5%200%200%200%20.353-.146l4.394-4.394a.5.5%200%200%200%20.146-.353V4.893a.5.5%200%200%200-.146-.353zM8%204c.535%200%20.954.462.9.995l-.35%203.507a.552.552%200%200%201-1.1%200L7.1%204.995A.905.905%200%200%201%208%204m.002%206a1%201%200%201%201%200%202%201%201%200%200%201%200-2%22/%3E%3C/svg%3E");}.pdoc .alert.danger{color:#842029;background-color:#f8d7da;border-color:#f5c2c7;background-image:url("data:image/svg+xml,%3Csvg%20xmlns%3D%22http%3A//www.w3.org/2000/svg%22%20width%3D%2224%22%20height%3D%2224%22%20fill%3D%22%23842029%22%20viewBox%3D%220%200%2016%2016%22%3E%3Cpath%20d%3D%22M5.52.359A.5.5%200%200%201%206%200h4a.5.5%200%200%201%20.474.658L8.694%206H12.5a.5.5%200%200%201%20.395.807l-7%209a.5.5%200%200%201-.873-.454L6.823%209.5H3.5a.5.5%200%200%201-.48-.641l2.5-8.5z%22/%3E%3C/svg%3E");}.pdoc .visually-hidden{position:absolute !important;width:1px !important;height:1px !important;padding:0 !important;margin:-1px !important;overflow:hidden !important;clip:rect(0, 0, 0, 0) !important;white-space:nowrap !important;border:0 !important;}.pdoc h1, .pdoc h2, .pdoc h3{font-weight:300;margin:.3em 0;padding:.2em 0;}.pdoc > section:not(.module-info) h1{font-size:1.5rem;font-weight:500;}.pdoc > section:not(.module-info) h2{font-size:1.4rem;font-weight:500;}.pdoc > section:not(.module-info) h3{font-size:1.3rem;font-weight:500;}.pdoc > section:not(.module-info) h4{font-size:1.2rem;}.pdoc > section:not(.module-info) h5{font-size:1.1rem;}.pdoc a{text-decoration:none;color:var(--link);}.pdoc a:hover{color:var(--link-hover);}.pdoc blockquote{margin-left:2rem;}.pdoc pre{border-top:1px solid var(--accent2);border-bottom:1px solid var(--accent2);margin-top:0;margin-bottom:1em;padding:.5rem 0 .5rem .5rem;overflow-x:auto;background-color:var(--code);}.pdoc code{color:var(--text);padding:.2em .4em;margin:0;font-size:85%;background-color:var(--accent);border-radius:6px;}.pdoc a > code{color:inherit;}.pdoc pre > code{display:inline-block;font-size:inherit;background:none;border:none;padding:0;}.pdoc > section:not(.module-info){margin-bottom:1.5rem;}.pdoc .modulename{margin-top:0;font-weight:bold;}.pdoc .modulename a{color:var(--link);transition:100ms all;}.pdoc .git-button{float:right;border:solid var(--link) 1px;}.pdoc .git-button:hover{background-color:var(--link);color:var(--pdoc-background);}.view-source-toggle-state,.view-source-toggle-state ~ .pdoc-code{display:none;}.view-source-toggle-state:checked ~ .pdoc-code{display:block;}.view-source-button{display:inline-block;float:right;font-size:.75rem;line-height:1.5rem;color:var(--muted);padding:0 .4rem 0 1.3rem;cursor:pointer;text-indent:-2px;}.view-source-button > span{visibility:hidden;}.module-info .view-source-button{float:none;display:flex;justify-content:flex-end;margin:-1.2rem .4rem -.2rem 0;}.view-source-button::before{position:absolute;content:"View Source";display:list-item;list-style-type:disclosure-closed;}.view-source-toggle-state:checked ~ .attr .view-source-button::before,.view-source-toggle-state:checked ~ .view-source-button::before{list-style-type:disclosure-open;}.pdoc .docstring{margin-bottom:1.5rem;}.pdoc section:not(.module-info) .docstring{margin-left:clamp(0rem, 5vw - 2rem, 1rem);}.pdoc .docstring .pdoc-code{margin-left:1em;margin-right:1em;}.pdoc h1:target,.pdoc h2:target,.pdoc h3:target,.pdoc h4:target,.pdoc h5:target,.pdoc h6:target,.pdoc .pdoc-code > pre > span:target{background-color:var(--active);box-shadow:-1rem 0 0 0 var(--active);}.pdoc .pdoc-code > pre > span:target{display:block;}.pdoc div:target > .attr,.pdoc section:target > .attr,.pdoc dd:target > a{background-color:var(--active);}.pdoc *{scroll-margin:2rem;}.pdoc .pdoc-code .linenos{user-select:none;}.pdoc .attr:hover{filter:contrast(0.95);}.pdoc section, .pdoc .classattr{position:relative;}.pdoc .headerlink{--width:clamp(1rem, 3vw, 2rem);position:absolute;top:0;left:calc(0rem - var(--width));transition:all 100ms ease-in-out;opacity:0;}.pdoc .headerlink::before{content:"#";display:block;text-align:center;width:var(--width);height:2.3rem;line-height:2.3rem;font-size:1.5rem;}.pdoc .attr:hover ~ .headerlink,.pdoc *:target > .headerlink,.pdoc .headerlink:hover{opacity:1;}.pdoc .attr{display:block;margin:.5rem 0 .5rem;padding:.4rem .4rem .4rem 1rem;background-color:var(--accent);overflow-x:auto;}.pdoc .classattr{margin-left:2rem;}.pdoc .decorator-deprecated{color:#842029;}.pdoc .decorator-deprecated ~ span{filter:grayscale(1) opacity(0.8);}.pdoc .name{color:var(--name);font-weight:bold;}.pdoc .def{color:var(--def);font-weight:bold;}.pdoc .signature{background-color:transparent;}.pdoc .param, .pdoc .return-annotation{white-space:pre;}.pdoc .signature.multiline .param{display:block;}.pdoc .signature.condensed .param{display:inline-block;}.pdoc .annotation{color:var(--annotation);}.pdoc .view-value-toggle-state,.pdoc .view-value-toggle-state ~ .default_value{display:none;}.pdoc .view-value-toggle-state:checked ~ .default_value{display:inherit;}.pdoc .view-value-button{font-size:.5rem;vertical-align:middle;border-style:dashed;margin-top:-0.1rem;}.pdoc .view-value-button:hover{background:white;}.pdoc .view-value-button::before{content:"show";text-align:center;width:2.2em;display:inline-block;}.pdoc .view-value-toggle-state:checked ~ .view-value-button::before{content:"hide";}.pdoc .inherited{margin-left:2rem;}.pdoc .inherited dt{font-weight:700;}.pdoc .inherited dt, .pdoc .inherited dd{display:inline;margin-left:0;margin-bottom:.5rem;}.pdoc .inherited dd:not(:last-child):after{content:", ";}.pdoc .inherited .class:before{content:"class ";}.pdoc .inherited .function a:after{content:"()";}.pdoc .search-result .docstring{overflow:auto;max-height:25vh;}.pdoc .search-result.focused > .attr{background-color:var(--active);}.pdoc .attribution{margin-top:2rem;display:block;opacity:0.5;transition:all 200ms;filter:grayscale(100%);}.pdoc .attribution:hover{opacity:1;filter:grayscale(0%);}.pdoc .attribution img{margin-left:5px;height:27px;vertical-align:bottom;width:50px;transition:all 200ms;}.pdoc table{display:block;width:max-content;max-width:100%;overflow:auto;margin-bottom:1rem;}.pdoc table th{font-weight:600;}.pdoc table th, .pdoc table td{padding:6px 13px;border:1px solid var(--accent2);}</style><style>.pdoc pre,.pdoc code,.pdoc .signature{font-family:SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono","Courier New", Courier, monospace;font-size:12px;line-height:1.4;}</style>
