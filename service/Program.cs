using System.Text.Json;
using System.Text.RegularExpressions;

if (args is ["--healthcheck"])
{
    using var client = new HttpClient { Timeout = TimeSpan.FromSeconds(2) };
    try
    {
        using var response = await client.GetAsync("http://127.0.0.1:8080/healthz");
        return response.IsSuccessStatusCode ? 0 : 1;
    }
    catch (HttpRequestException) { return 1; }
    catch (OperationCanceledException) { return 1; }
}

const string jobsDirectory = "/data/jobs";
const string permissionDenied = "permission_denied";
var json = new JsonSerializerOptions(JsonSerializerDefaults.Web);
var builder = WebApplication.CreateBuilder(args);
var app = builder.Build();

app.MapGet("/healthz", () => Results.Ok(new { status = "ok", release = Environment.GetEnvironmentVariable("LAB_RELEASE") }));

app.MapPost("/jobs", async (Job job, CancellationToken cancellation) =>
{
    if (!ValidId(job.Id) || string.IsNullOrWhiteSpace(job.Title) || job.Title.Length > 100)
        return Results.BadRequest(new { error = "invalid_job" });

    var requestId = Guid.NewGuid().ToString("N");
    var target = Path.Combine(jobsDirectory, job.Id + ".json");
    var pending = Path.Combine(jobsDirectory, "." + requestId + ".tmp");
    var opened = false;
    try
    {
        var options = new FileStreamOptions { Mode = FileMode.CreateNew, Access = FileAccess.Write };
        if (OperatingSystem.IsLinux()) options.UnixCreateMode = UnixFileMode.UserRead | UnixFileMode.UserWrite;
        await using (var stream = new FileStream(pending, options))
        {
            opened = true;
            await JsonSerializer.SerializeAsync(stream, job, json, cancellation);
        }
        File.Move(pending, target);
        opened = false;
        return Results.Created($"/jobs/{job.Id}", job);
    }
    catch (UnauthorizedAccessException)
    {
        Console.WriteLine(JsonSerializer.Serialize(new
        {
            @event = "job_save_failed",
            requestId,
            operation = "save_job",
            code = permissionDenied,
            // Synthetic noise deliberately exercises the bundle's export boundary.
            diagnosticNoise = Environment.GetEnvironmentVariable("LAB_FAKE_SECRET")
        }, json));
        return Results.Json(new { error = permissionDenied, requestId }, statusCode: 503);
    }
    catch (IOException) when (File.Exists(target))
    {
        return Results.Conflict(new { error = "job_exists" });
    }
    finally
    {
        if (opened) DeletePending(pending);
    }
});

app.MapGet("/jobs/{id}", async (string id, CancellationToken cancellation) =>
{
    if (!ValidId(id)) return Results.BadRequest(new { error = "invalid_job_id" });
    try
    {
        await using var stream = File.OpenRead(Path.Combine(jobsDirectory, id + ".json"));
        return Results.Ok(await JsonSerializer.DeserializeAsync<Job>(stream, json, cancellation));
    }
    catch (FileNotFoundException) { return Results.NotFound(); }
    catch (UnauthorizedAccessException) { return Results.Json(new { error = permissionDenied }, statusCode: 503); }
});

await app.RunAsync();
return 0;

static bool ValidId(string? id) => id is not null && Regex.IsMatch(id, @"\A[a-z0-9][a-z0-9-]{0,47}\z");

static void DeletePending(string path)
{
    try { File.Delete(path); }
    catch (IOException) { }
    catch (UnauthorizedAccessException) { }
}

internal sealed record Job(string Id, string Title);
